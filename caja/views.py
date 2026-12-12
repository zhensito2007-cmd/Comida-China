import json
import re
from functools import wraps
from datetime import datetime, timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.db.models.deletion import ProtectedError
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import AnularForm, CategoriaForm, MenuForm, ProductoForm, parsear_componentes
from .boleta import calcular_totales, etiqueta_impuesto, texto_boleta
from .impresion import ErrorImpresora, imprimir
from .models import METODOS_PAGO, Categoria, Config, DetalleVenta, Menu, MenuItem, Producto, Venta


def admin_requerido(vista):
    """Solo personal administrador (is_staff); el resto recibe 403."""
    @login_required
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envoltura


def _volver(request, defecto):
    destino = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return redirect(defecto)
    return redirect(destino)


def _modal(request, form, titulo, action, mensaje_ok):
    """Formulario dentro de una ventana modal: JSON {ok} al guardar, HTML (422) si hay errores."""
    if request.method == "POST":
        if form.is_valid():
            obj = form.save()
            messages.success(request, mensaje_ok.format(obj=obj))
            return JsonResponse({"ok": True})
        status = 422
    else:
        status = 200
    return render(request, "caja/_modal_form.html", {"form": form, "titulo": titulo, "action": action}, status=status)


@login_required
def inicio(request):
    """Pantalla de entrada: administradores al panel, trabajadores directo a vender."""
    return redirect("panel" if request.user.is_staff else "venta")


@admin_requerido
def panel(request):
    hoy = timezone.localdate()
    r = Venta.objects.vigentes().filter(fecha__date=hoy).aggregate(n=Count("id"), total=Sum("total"))
    n, total = r["n"] or 0, r["total"] or 0
    top = list(DetalleVenta.objects.filter(venta__anulada_en__isnull=True, venta__fecha__date=hoy).values("nombre")
               .annotate(c=Sum("cantidad")).order_by("-c", "nombre")[:5])
    for p in top:
        p["pct"] = round(p["c"] * 100 / top[0]["c"])
    dias = [hoy - timedelta(days=i) for i in range(6, -1, -1)]
    por_dia = {d["dia"]: d["t"] for d in Venta.objects.vigentes().filter(fecha__date__gte=dias[0])
               .annotate(dia=TruncDate("fecha")).values("dia").annotate(t=Sum("total"))}
    mayor = max(por_dia.values(), default=0)
    semana = [{"dia": d, "total": por_dia.get(d, 0),
               "pct": round(por_dia.get(d, 0) * 100 / mayor) if mayor else 0} for d in dias]
    return render(request, "caja/panel.html", {
        "hoy": hoy, "n": n, "total": total, "promedio": round(total / n) if n else 0,
        "top": top, "semana": semana, "ultimas": Venta.objects.vigentes()[:8],
    })


def _menus_vendibles():
    menus = Menu.objects.filter(activo=True).prefetch_related("items__producto")
    return [m for m in menus if m.analisis["vendible"]]


@login_required
def venta(request):
    productos = [
        {"id": p.id, "codigo": p.codigo, "nombre": p.nombre, "precio": p.precio,
         "categoria": p.categoria.nombre if p.categoria else "Otros",
         "var_nombre": p.var_nombre, "var_precio": p.var_precio}
        for p in Producto.objects.filter(activo=True).select_related("categoria")
    ]
    menus = [{"id": m.id, "nombre": m.nombre, "precio": m.analisis["final"], "ahorro": m.analisis["ahorro"],
              "contenido": [f"{l['item'].cantidad} x {l['item'].nombre_completo}" for l in m.analisis["lineas"]]}
             for m in _menus_vendibles()]
    categorias = list(dict.fromkeys(p["categoria"] for p in productos))
    return render(request, "caja/venta.html", {"productos": productos, "menus": menus, "categorias": categorias,
                                               "puede_descontar": _puede_descontar(request.user, Config.actual())})


class PedidoInvalido(Exception):
    pass


def _puede_descontar(usuario, config):
    """Descuentos: solo administradores, salvo que el negocio los habilite también para trabajadores."""
    return usuario.is_staff or config.descuentos_trabajadores


def _armar_lineas(items):
    """Valida el pedido y calcula cada línea con los precios de la base de datos (nunca los del navegador).
    Devuelve [(nombre, precio, cantidad, menu_o_None, contenido)]."""
    if not isinstance(items, list) or not items:
        raise PedidoInvalido("El pedido está vacío")
    pedido_p, pedido_m = {}, {}
    for it in items:
        try:
            cant = int(it["cantidad"])
            if not 1 <= cant <= 999:
                raise ValueError
            if "menu" in it:
                clave = int(it["menu"])
                pedido_m[clave] = pedido_m.get(clave, 0) + cant
            else:
                clave = (int(it["id"]), bool(it.get("variante")))
                pedido_p[clave] = pedido_p.get(clave, 0) + cant
        except (KeyError, TypeError, ValueError):
            raise PedidoInvalido("Pedido inválido")
    productos = Producto.objects.filter(activo=True).in_bulk({pid for pid, _ in pedido_p})
    menus = Menu.objects.filter(activo=True).prefetch_related("items__producto").in_bulk(pedido_m)
    lineas = []
    for (pid, var), cant in pedido_p.items():
        p = productos.get(pid)
        if p is None:
            raise PedidoInvalido("Hay un producto que ya no existe o está desactivado. Actualiza la pantalla.")
        if var and not (p.var_nombre and p.var_precio):
            raise PedidoInvalido(f"«{p.nombre}» no tiene esa variante.")
        nombre, precio = (f"{p.nombre} ({p.var_nombre})", p.var_precio) if var else (p.nombre, p.precio)
        lineas.append((nombre, precio, cant, None, []))
    for mid, cant in pedido_m.items():
        m = menus.get(mid)
        if m is None or not m.analisis["vendible"]:
            raise PedidoInvalido("Hay un menú que no está disponible. Actualiza la pantalla.")
        contenido = [{"nombre": l["item"].nombre_completo, "cantidad": l["item"].cantidad} for l in m.analisis["lineas"]]
        lineas.append((m.nombre, m.analisis["final"], cant, m, contenido))
    return lineas


def _calcular_descuento(subtotal, desc):
    """desc: {"tipo": "monto" | "porcentaje", "valor": n}. Devuelve el monto en pesos."""
    if not desc:
        return 0
    try:
        tipo, valor = desc.get("tipo"), int(desc.get("valor") or 0)
    except (AttributeError, TypeError, ValueError):
        raise PedidoInvalido("Descuento inválido")
    if valor < 0:
        raise PedidoInvalido("El descuento no puede ser negativo")
    if valor == 0:
        return 0
    if tipo == "porcentaje":
        if valor > 100:
            raise PedidoInvalido("El porcentaje de descuento debe estar entre 0 y 100")
        monto = (subtotal * valor + 50) // 100       # redondeo hacia arriba en .5, igual que el navegador
    elif tipo == "monto":
        monto = valor
    else:
        raise PedidoInvalido("Descuento inválido")
    if monto >= subtotal:
        raise PedidoInvalido("El descuento no puede ser igual o mayor al total del pedido")
    return monto


TOKEN_VALIDO = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _respuesta_venta(v, repetida=False):
    return JsonResponse({"url": f"/boleta/{v.pk}/?auto=1", "folio": v.pk, "repetida": repetida})


def _venta_del_token(token, usuario):
    """Si ya hay una venta con este token: se devuelve SOLO si es de este mismo cajero (reintento legítimo);
    si es de otro, se responde 409 sin revelar nada de ella. Sin venta previa devuelve None."""
    previa = Venta.objects.filter(token=token).first()
    if previa is None:
        return None
    if previa.cajero_id != usuario.id:
        return JsonResponse({"error": "Ese identificador de cobro ya se usó. Actualiza la pantalla."}, status=409)
    return _respuesta_venta(previa, repetida=True)


@login_required
@require_POST
def crear_venta(request):
    """Registra una venta. El «token» identifica el intento de cobro: si llega otra vez (doble clic, reintento
    tras un corte de conexión) NO se crea una segunda venta: se devuelve la que ya se registró."""
    try:
        datos = json.loads(request.body)
        token = datos.get("token")
        if not isinstance(token, str) or not TOKEN_VALIDO.match(token):
            raise PedidoInvalido("Falta el identificador del cobro. Actualiza la pantalla e inténtalo de nuevo.")
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Pedido inválido"}, status=400)
    except PedidoInvalido as e:
        return JsonResponse({"error": str(e)}, status=400)

    respuesta = _venta_del_token(token, request.user)
    if respuesta:
        return respuesta

    try:
        lineas = _armar_lineas(datos.get("items"))
        nota = str(datos.get("nota", ""))[:120]
        metodo = datos.get("metodo_pago")
        if metodo not in dict(METODOS_PAGO):
            raise PedidoInvalido("Elige el método de pago")
        subtotal = sum(precio * cant for _, precio, cant, _, _ in lineas)
        descuento = _calcular_descuento(subtotal, datos.get("descuento"))
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Pedido inválido"}, status=400)
    except PedidoInvalido as e:
        return JsonResponse({"error": str(e)}, status=400)

    config = Config.actual()
    if descuento and not _puede_descontar(request.user, config):
        return JsonResponse({"error": "Solo un administrador puede dar descuentos."}, status=403)
    try:
        with transaction.atomic():
            # Dentro de la transacción: si otra petición con el mismo token se coló, se devuelve esa venta.
            respuesta = _venta_del_token(token, request.user)
            if respuesta:
                return respuesta
            v = Venta.objects.create(nota=nota, metodo_pago=metodo, descuento=descuento, token=token, cajero=request.user,
                                     impuesto_nombre=config.impuesto_nombre, impuesto_pct=config.iva_pct,
                                     impuesto_incluido=config.impuesto_incluido)
            for nombre, precio, cant, menu, contenido in lineas:
                DetalleVenta.objects.create(venta=v, nombre=nombre, precio=precio, cantidad=cant, menu=menu,
                                            contenido=contenido, codigo="")
            v.neto, v.iva, v.total = calcular_totales(subtotal - descuento, config.iva_pct, config.impuesto_incluido)
            v.save()
    except IntegrityError:        # carrera entre dos peticiones con el mismo token (otras bases de datos)
        respuesta = _venta_del_token(token, request.user)
        if respuesta:
            return respuesta
        raise
    return _respuesta_venta(v)


@login_required
def boleta(request, pk):
    v = get_object_or_404(Venta, pk=pk)
    config = Config.actual()
    return render(request, "caja/boleta.html", {
        "venta": v, "texto": texto_boleta(v, config), "papel": config.papel, "etiqueta_impuesto": etiqueta_impuesto(v, config),
        "auto": request.GET.get("auto") == "1" and not v.anulada,
        "repetida": request.GET.get("repetida") == "1",
        "usb": bool(config.imp_vid and config.imp_pid),
    })


@login_required
@require_POST
def imprimir_usb(request, pk):
    v = get_object_or_404(Venta, pk=pk)
    config = Config.actual()
    try:
        imprimir(texto_boleta(v, config), config)
        messages.success(request, "Enviada a la impresora.")
    except ErrorImpresora as e:
        messages.error(request, str(e))
    return redirect("boleta", pk=pk)


def _fecha(texto, defecto):
    try:
        return datetime.strptime(texto, "%Y-%m-%d").date()
    except ValueError:
        return defecto


@login_required
def historial(request):
    hoy = timezone.localdate()
    folio = request.GET.get("folio", "").strip().lstrip("#")
    desde, hasta = _fecha(request.GET.get("desde", ""), hoy), _fecha(request.GET.get("hasta", ""), hoy)
    if desde > hasta:
        desde, hasta = hasta, desde
    lista = Venta.objects.select_related("cajero", "anulada_por").prefetch_related("detalles")
    if folio.isdigit():
        lista = lista.filter(pk=int(folio))
    else:
        folio = ""
        lista = lista.filter(fecha__date__gte=desde, fecha__date__lte=hasta)
    resumen = lista.vigentes().aggregate(n=Count("id"), total=Sum("total"), descuentos=Sum("descuento"))
    n_anuladas = lista.filter(anulada_en__isnull=False).count()
    pagina = Paginator(lista, 25).get_page(request.GET.get("pagina"))
    parametros = request.GET.copy()
    parametros.pop("pagina", None)
    return render(request, "caja/ventas.html", {
        "pagina": pagina, "folio": folio, "desde": desde, "hasta": hasta, "n": resumen["n"] or 0,
        "total": resumen["total"] or 0, "descuentos": resumen["descuentos"] or 0, "n_anuladas": n_anuladas,
        "parametros": parametros.urlencode(),
    })


@admin_requerido
def venta_anular(request, pk):
    """Anula una venta (nunca se borra): pide motivo y guarda usuario y fecha. Solo ventas aún no cerradas."""
    v = get_object_or_404(Venta, pk=pk)
    form = AnularForm(request.POST or None, venta=v, usuario=request.user)
    status = 200
    if request.method == "POST":
        status = 422
        if form.is_valid():
            try:
                form.save()
                messages.success(request, f"Venta N° {v.pk} anulada.")
                return JsonResponse({"ok": True})
            except ValidationError as e:
                form.add_error(None, e)
    return render(request, "caja/_modal_form.html", {"form": form, "titulo": f"Anular la venta N° {v.pk}",
                                                     "action": request.path, "boton": "Anular venta", "peligro": True}, status=status)


# ------------------------------ PRODUCTOS ------------------------------
@admin_requerido
def productos(request):
    q = request.GET.get("q", "").strip()
    cat = request.GET.get("categoria", "")
    estado = request.GET.get("estado", "activos")
    lista = Producto.objects.select_related("categoria")
    if q:
        lista = lista.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q))
    if cat == "sin":
        lista = lista.filter(categoria__isnull=True)
    elif cat.isdigit():
        lista = lista.filter(categoria_id=int(cat))
    if estado == "activos":
        lista = lista.filter(activo=True)
    elif estado == "inactivos":
        lista = lista.filter(activo=False)
    return render(request, "caja/productos.html", {
        "productos": lista, "categorias": Categoria.objects.all(), "q": q, "cat": cat, "estado": estado,
    })


@admin_requerido
def producto_form(request, pk=None):
    obj = get_object_or_404(Producto, pk=pk) if pk else None
    form = ProductoForm(request.POST or None, instance=obj)
    return _modal(request, form, "Editar producto" if obj else "Nuevo producto",
                  request.path, "Producto guardado: {obj.nombre}")


@admin_requerido
@require_POST
def producto_estado(request, pk):
    p = get_object_or_404(Producto, pk=pk)
    p.activo = not p.activo
    p.save(update_fields=["activo"])
    messages.success(request, f"«{p.nombre}» {'activado' if p.activo else 'desactivado'}.")
    return _volver(request, "productos")


@admin_requerido
@require_POST
def producto_eliminar(request, pk):
    p = get_object_or_404(Producto, pk=pk)
    try:
        p.delete()
        messages.success(request, f"«{p.nombre}» eliminado. Las ventas anteriores no cambian.")
    except ProtectedError:
        messages.error(request, f"«{p.nombre}» se usa en un menú; quítalo del menú o desactívalo.")
    return _volver(request, "productos")


# ------------------------------ CATEGORÍAS ------------------------------
@admin_requerido
def categorias(request):
    return render(request, "caja/categorias.html", {"categorias": Categoria.objects.annotate(n=Count("productos"))})


@admin_requerido
def categoria_form(request, pk=None):
    obj = get_object_or_404(Categoria, pk=pk) if pk else None
    form = CategoriaForm(request.POST or None, instance=obj)
    return _modal(request, form, "Editar categoría" if obj else "Nueva categoría",
                  request.path, "Categoría guardada: {obj.nombre}")


@admin_requerido
@require_POST
def categoria_eliminar(request, pk):
    c = get_object_or_404(Categoria, pk=pk)
    if c.productos.exists():
        messages.error(request, f"No se puede eliminar «{c.nombre}»: tiene productos. Muévelos a otra categoría primero.")
    else:
        c.delete()
        messages.success(request, f"Categoría «{c.nombre}» eliminada.")
    return _volver(request, "categorias")


# ------------------------------ MENÚS Y COMBOS ------------------------------
@admin_requerido
def menus(request):
    return render(request, "caja/menus.html", {
        "menus": Menu.objects.prefetch_related("items__producto"),
    })


def _datos_editor(menu, filas, form, errores):
    opciones = []
    for p in Producto.objects.filter(Q(activo=True) | Q(en_menus__menu=menu) if menu else Q(activo=True)).distinct():
        opciones.append({"v": str(p.pk), "nombre": p.nombre, "precio": p.precio})
        if p.var_nombre and p.var_precio:
            opciones.append({"v": f"{p.pk}:v", "nombre": f"{p.nombre} ({p.var_nombre})", "precio": p.var_precio})
    return {"form": form, "menu": menu, "opciones": opciones, "filas": filas, "errores": errores}


@admin_requerido
def menu_form(request, pk=None):
    menu = get_object_or_404(Menu.objects.prefetch_related("items__producto"), pk=pk) if pk else None
    if request.method == "POST":
        form = MenuForm(request.POST, instance=menu)
        valores, cants = request.POST.getlist("comp_producto"), request.POST.getlist("comp_cantidad")
        lista, errores = parsear_componentes(valores, cants)
        filas = [{"v": v, "cantidad": c} for v, c in zip(valores, cants)]
        ok = form.is_valid()
        especial = form.cleaned_data.get("precio_especial") if ok else None
        normal = sum((p.var_precio if var else p.precio) * c for p, var, c in lista)
        if ok and especial and lista and not errores and especial > normal:
            form.add_error("precio_especial", f"No puede ser mayor que la suma de los productos (${normal:,}).".replace(",", "."))
            ok = False
        if ok and not errores:
            with transaction.atomic():
                m = form.save()
                m.items.all().delete()
                MenuItem.objects.bulk_create([MenuItem(menu=m, producto=p, variante=var, cantidad=c) for p, var, c in lista])
            messages.success(request, f"Menú guardado: {m.nombre}")
            return redirect("menus")
        return render(request, "caja/menu_form.html", _datos_editor(menu, filas, form, errores), status=422)
    filas = [{"v": f"{i.producto_id}:v" if i.variante else str(i.producto_id), "cantidad": i.cantidad}
             for i in menu.items.all()] if menu else []
    return render(request, "caja/menu_form.html", _datos_editor(menu, filas, MenuForm(instance=menu), []))


@admin_requerido
@require_POST
def menu_duplicar(request, pk):
    original = get_object_or_404(Menu.objects.prefetch_related("items"), pk=pk)
    with transaction.atomic():
        nombre, n = f"{original.nombre} (copia)", 2
        while Menu.objects.filter(nombre__iexact=nombre).exists():
            nombre, n = f"{original.nombre} (copia {n})", n + 1
        copia = Menu.objects.create(nombre=nombre, descripcion=original.descripcion,
                                    precio_especial=original.precio_especial, activo=False)
        MenuItem.objects.bulk_create([MenuItem(menu=copia, producto_id=i.producto_id, variante=i.variante,
                                               cantidad=i.cantidad) for i in original.items.all()])
    messages.success(request, f"Menú duplicado como «{copia.nombre}». Quedó desactivado: edítalo y actívalo cuando esté listo.")
    return redirect("menu_editar", pk=copia.pk)


@admin_requerido
@require_POST
def menu_estado(request, pk):
    m = get_object_or_404(Menu, pk=pk)
    m.activo = not m.activo
    m.save(update_fields=["activo"])
    messages.success(request, f"«{m.nombre}» {'activado' if m.activo else 'desactivado'}.")
    return redirect("menus")


@admin_requerido
@require_POST
def menu_eliminar(request, pk):
    m = get_object_or_404(Menu, pk=pk)
    m.delete()
    messages.success(request, f"Menú «{m.nombre}» eliminado. Las ventas anteriores no cambian.")
    return redirect("menus")
