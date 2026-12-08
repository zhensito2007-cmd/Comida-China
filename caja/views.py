import json
from functools import wraps
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.deletion import ProtectedError
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import CategoriaForm, ProductoForm
from .boleta import calcular_totales, texto_boleta
from .impresion import ErrorImpresora, imprimir
from .models import Categoria, Config, DetalleVenta, Producto, Venta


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
def panel(request):
    hoy = timezone.localdate()
    r = Venta.objects.filter(fecha__date=hoy).aggregate(n=Count("id"), total=Sum("total"))
    n, total = r["n"] or 0, r["total"] or 0
    top = list(DetalleVenta.objects.filter(venta__fecha__date=hoy).values("nombre")
               .annotate(c=Sum("cantidad")).order_by("-c", "nombre")[:5])
    for p in top:
        p["pct"] = round(p["c"] * 100 / top[0]["c"])
    dias = [hoy - timedelta(days=i) for i in range(6, -1, -1)]
    por_dia = {d["dia"]: d["t"] for d in Venta.objects.filter(fecha__date__gte=dias[0])
               .annotate(dia=TruncDate("fecha")).values("dia").annotate(t=Sum("total"))}
    mayor = max(por_dia.values(), default=0)
    semana = [{"dia": d, "total": por_dia.get(d, 0),
               "pct": round(por_dia.get(d, 0) * 100 / mayor) if mayor else 0} for d in dias]
    return render(request, "caja/panel.html", {
        "hoy": hoy, "n": n, "total": total, "promedio": round(total / n) if n else 0,
        "top": top, "semana": semana, "ultimas": Venta.objects.all()[:8],
    })


@login_required
def venta(request):
    productos = [
        {"id": p.id, "codigo": p.codigo, "nombre": p.nombre, "precio": p.precio,
         "categoria": p.categoria.nombre if p.categoria else "Otros",
         "var_nombre": p.var_nombre, "var_precio": p.var_precio}
        for p in Producto.objects.filter(activo=True).select_related("categoria")
    ]
    categorias = list(dict.fromkeys(p["categoria"] for p in productos))
    return render(request, "caja/venta.html", {"productos": productos, "categorias": categorias})


@login_required
@require_POST
def crear_venta(request):
    """Recibe {items: [{id, variante, cantidad}], nota}. Los precios se leen de la base de datos,
    nunca del navegador."""
    try:
        datos = json.loads(request.body)
        pedido = [(int(i["id"]), bool(i.get("variante")), int(i["cantidad"])) for i in datos["items"]]
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": "Pedido inválido"}, status=400)
    if not pedido or any(c < 1 for _, _, c in pedido):
        return JsonResponse({"error": "El pedido está vacío"}, status=400)

    productos = Producto.objects.filter(activo=True).in_bulk([i for i, _, _ in pedido])
    if len(productos) != len({i for i, _, _ in pedido}):
        return JsonResponse({"error": "Hay un producto que ya no existe o está desactivado. Actualiza la pantalla."}, status=400)

    config = Config.actual()
    with transaction.atomic():
        v = Venta.objects.create(nota=str(datos.get("nota", ""))[:120])
        total = 0
        for pid, usar_var, cant in pedido:
            p = productos[pid]
            if usar_var and p.var_nombre and p.var_precio is not None:
                nombre, precio = f"{p.nombre} ({p.var_nombre})", p.var_precio
            else:
                nombre, precio = p.nombre, p.precio
            DetalleVenta.objects.create(venta=v, codigo=p.codigo, nombre=nombre,
                                        precio=precio, cantidad=cant)
            total += precio * cant
        v.neto, v.iva, v.total = calcular_totales(total, config.iva_pct)
        v.save()
    return JsonResponse({"url": f"/boleta/{v.pk}/?auto=1"})


@login_required
def boleta(request, pk):
    v = get_object_or_404(Venta, pk=pk)
    config = Config.actual()
    return render(request, "caja/boleta.html", {
        "venta": v, "texto": texto_boleta(v, config), "papel": config.papel,
        "auto": request.GET.get("auto") == "1",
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


@login_required
def historial(request):
    try:
        dia = datetime.strptime(request.GET.get("fecha", ""), "%Y-%m-%d").date()
    except ValueError:
        dia = timezone.localdate()
    lista = Venta.objects.filter(fecha__date=dia)
    resumen = lista.aggregate(n=Count("id"), total=Sum("total"))
    return render(request, "caja/ventas.html", {
        "ventas": lista, "dia": dia, "n": resumen["n"] or 0, "total": resumen["total"] or 0,
    })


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
