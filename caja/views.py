import json
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .boleta import calcular_totales, texto_boleta
from .impresion import ErrorImpresora, imprimir
from .models import Categoria, Config, DetalleVenta, Producto, Venta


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

    productos = Producto.objects.in_bulk([i for i, _, _ in pedido])
    if len(productos) != len({i for i, _, _ in pedido}):
        return JsonResponse({"error": "Hay un producto que ya no existe"}, status=400)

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
def ventas(request):
    try:
        dia = datetime.strptime(request.GET.get("fecha", ""), "%Y-%m-%d").date()
    except ValueError:
        dia = timezone.localdate()
    lista = Venta.objects.filter(fecha__date=dia)
    resumen = lista.aggregate(n=Count("id"), total=Sum("total"))
    return render(request, "caja/ventas.html", {
        "ventas": lista, "dia": dia, "n": resumen["n"] or 0, "total": resumen["total"] or 0,
    })
