"""Administración: usuarios, estadísticas, cierre de caja y configuración (solo administradores)."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import OperationalError, transaction
from django.db.models import Max, Min
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import reportes, respaldos
from .forms import CierreForm, ConfigForm, UsuarioForm, motivo_bloqueo
from .models import Cierre, Config, Venta
from .views import _fecha, _modal, admin_requerido

User = get_user_model()


# ------------------------------ PERSONAL Y USUARIOS ------------------------------
@admin_requerido
def usuarios(request):
    return render(request, "caja/usuarios.html", {"usuarios": User.objects.order_by("-is_active", "username")})


@admin_requerido
def usuario_form(request, pk=None):
    obj = get_object_or_404(User, pk=pk) if pk else None
    form = UsuarioForm(request.POST or None, instance=obj, actual=request.user)
    return _modal(request, form, "Editar usuario" if obj else "Nuevo usuario", request.path,
                  "Usuario guardado: {obj.username}")


@admin_requerido
@require_POST
def usuario_estado(request, pk):
    u = get_object_or_404(User, pk=pk)
    activar = not u.is_active
    msg = None if activar else motivo_bloqueo(u, request.user, u.is_staff)
    if msg:
        messages.error(request, msg)
    else:
        u.is_active = activar
        u.save(update_fields=["is_active"])
        messages.success(request, f"Cuenta de «{u.username}» {'activada' if activar else 'desactivada'}.")
    return redirect("usuarios")


# ------------------------------ ESTADÍSTICAS ------------------------------
@admin_requerido
def estadisticas(request):
    hoy = timezone.localdate()
    desde, hasta = _fecha(request.GET.get("desde", ""), hoy - timedelta(days=29)), _fecha(request.GET.get("hasta", ""), hoy)
    if desde > hasta:
        desde, hasta = hasta, desde
    agrupar = request.GET.get("agrupar", "dia")
    if agrupar not in ("dia", "semana", "mes"):
        agrupar = "dia"
    ventas = Venta.objects.vigentes().filter(fecha__date__gte=desde, fecha__date__lte=hasta)
    productos, menus = reportes.mas_vendidos(ventas)
    metodos = reportes.por_metodo(ventas)
    resumen = reportes.resumen(ventas)
    for m in metodos:
        m["pct"] = round(m["total"] * 100 / resumen["total"]) if resumen["total"] else 0
    serie = reportes.serie(ventas, agrupar, desde, hasta)
    return render(request, "caja/estadisticas.html", {
        "desde": desde, "hasta": hasta, "agrupar": agrupar, "resumen": resumen, "serie": serie,
        "productos": productos, "menus": menus, "metodos": metodos,
    })


# ------------------------------ CIERRE DE CAJA ------------------------------
def _abiertas():
    return Venta.objects.filter(cierre__isnull=True)


@admin_requerido
def cierre(request):
    abiertas = _abiertas().vigentes()
    limites = abiertas.aggregate(desde=Min("fecha"), hasta=Max("fecha"))
    metodos = reportes.por_metodo(abiertas)
    return render(request, "caja/cierre.html", {
        "resumen": reportes.resumen(abiertas), "metodos": metodos, "limites": limites,
        "efectivo": next(m["total"] for m in metodos if m["clave"] == "efectivo"),
        "atrasadas": bool(limites["desde"] and timezone.localtime(limites["desde"]).date() < timezone.localdate()),
        "form": CierreForm(), "cierres": Cierre.objects.select_related("usuario")[:30],
    })


@admin_requerido
@require_POST
def cierre_cerrar(request):
    form = CierreForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revisa los montos del cierre: " + " ".join(e for l in form.errors.values() for e in l))
        return redirect("cierre")
    try:
        with transaction.atomic():
            # Se cierra todo lo registrado hasta la última venta abierta que se ve aquí; una venta que entre
            # después queda para el próximo cierre. Se actualiza por rango (no por lista de ids), así funciona
            # igual con 10 que con 100.000 ventas.
            tope = _abiertas().aggregate(m=Max("pk"))["m"]
            ventas = _abiertas().filter(pk__lte=tope) if tope else Venta.objects.none()
            vigentes = ventas.vigentes()
            if not vigentes.exists():
                messages.error(request, "No hay ventas por cerrar.")
                return redirect("cierre")
            limites = vigentes.aggregate(desde=Min("fecha"), hasta=Max("fecha"))
            resumen, metodos = reportes.resumen(vigentes), reportes.por_metodo(vigentes)
            fondo = form.cleaned_data["fondo_inicial"] or 0
            en_efectivo = next(m["total"] for m in metodos if m["clave"] == "efectivo")
            c = Cierre.objects.create(
                usuario=request.user, desde=limites["desde"], hasta=limites["hasta"], n_ventas=resumen["n"],
                total=resumen["total"], descuentos=resumen["descuentos"], por_metodo=metodos, fondo_inicial=fondo,
                efectivo_esperado=fondo + en_efectivo, efectivo_contado=form.cleaned_data["efectivo_contado"],
                nota=form.cleaned_data["nota"])
            ventas.update(cierre=c)
    except OperationalError:
        messages.error(request, "El sistema está ocupado con otra operación. Espera unos segundos e inténtalo de nuevo.")
        return redirect("cierre")
    messages.success(request, f"Caja cerrada: cierre N° {c.pk}.")
    try:
        respaldos.crear_respaldo("cierre")
    except Exception as e:     # el cierre ya quedó guardado; solo se avisa
        messages.warning(request, f"El cierre se guardó, pero no se pudo crear el respaldo automático: {e}")
    return redirect("cierre_detalle", pk=c.pk)


@admin_requerido
def cierre_detalle(request, pk):
    return render(request, "caja/cierre_detalle.html", {"c": get_object_or_404(Cierre.objects.select_related("usuario"), pk=pk),
                                                        "negocio_config": Config.actual()})


# ------------------------------ CONFIGURACIÓN ------------------------------
@admin_requerido
def configuracion(request):
    form = ConfigForm(request.POST or None, instance=Config.actual())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Configuración guardada. Los próximos comprobantes usarán estos datos.")
        return redirect("configuracion")
    return render(request, "caja/configuracion.html", {"form": form, "respaldos": respaldos.listar()[:8]},
                  status=422 if request.method == "POST" else 200)


@admin_requerido
@require_POST
def respaldo_ahora(request):
    try:
        ruta = respaldos.crear_respaldo("manual")
        messages.success(request, f"Respaldo creado: {ruta.name}")
    except respaldos.ErrorRespaldo as e:
        messages.error(request, f"No se pudo respaldar: {e}")
    return redirect("configuracion")
