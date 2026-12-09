"""Cálculos de estadísticas y cierre de caja. Todo sale de las ventas reales registradas."""
from datetime import timedelta

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek

from .models import METODOS_PAGO, DetalleVenta


def resumen(ventas):
    r = ventas.aggregate(n=Count("id"), total=Sum("total"), descuentos=Sum("descuento"))
    n, total = r["n"] or 0, r["total"] or 0
    return {"n": n, "total": total, "descuentos": r["descuentos"] or 0, "promedio": round(total / n) if n else 0}


def por_metodo(ventas):
    """Una fila por método de pago (aunque no tenga ventas) y «Sin registrar» solo si hay ventas antiguas."""
    filas = {r["metodo_pago"]: r for r in ventas.values("metodo_pago").annotate(n=Count("id"), total=Sum("total"))}
    salida = []
    for clave, nombre in METODOS_PAGO + [("", "Sin registrar")]:
        r = filas.get(clave)
        if r or clave:
            salida.append({"clave": clave, "nombre": nombre, "n": r["n"] if r else 0, "total": r["total"] if r else 0})
    return salida


def serie(ventas, agrupar, desde, hasta):
    """Ventas por día, semana o mes. Los días sin ventas aparecen en 0 para que el gráfico sea continuo."""
    trunc = {"dia": TruncDate, "semana": TruncWeek, "mes": TruncMonth}[agrupar]
    datos = {}
    for r in ventas.annotate(p=trunc("fecha")).values("p").annotate(n=Count("id"), total=Sum("total")):
        clave = r["p"].date() if hasattr(r["p"], "date") else r["p"]
        datos[clave] = r
    claves = sorted(datos)
    if agrupar == "dia" and (hasta - desde).days <= 400:
        claves = [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)]
    filas, acumulado = [], 0
    for c in claves:
        r = datos.get(c)
        total = r["total"] if r else 0
        acumulado += total
        filas.append({"periodo": c, "n": r["n"] if r else 0, "total": total, "acumulado": acumulado})
    mayor = max((f["total"] for f in filas), default=0)
    for f in filas:
        f["pct"] = round(f["total"] * 100 / mayor) if mayor else 0
    return filas


def _ranking(lineas, limite=10):
    filas = list(lineas.values("nombre").annotate(c=Sum("cantidad"), t=Sum(F("precio") * F("cantidad")))
                 .order_by("-c", "nombre")[:limite])
    for f in filas:
        f["pct"] = round(f["c"] * 100 / filas[0]["c"])
    return filas


def mas_vendidos(ventas):
    """(productos vendidos sueltos, menús vendidos). Un menú se distingue por llevar contenido guardado."""
    lineas = DetalleVenta.objects.filter(venta__in=ventas)
    return _ranking(lineas.filter(contenido=[])), _ranking(lineas.exclude(contenido=[]))
