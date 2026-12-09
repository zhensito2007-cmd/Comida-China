"""Cálculo de totales y armado del texto de la boleta (misma lógica que pos.py)."""
import textwrap
from decimal import Decimal

from django.utils import timezone


def fmt(n):
    """1500 -> 1.500"""
    return f"{n:,}".replace(",", ".")


def calcular_totales(total, iva_pct):
    """Los precios YA incluyen IVA. Devuelve (neto, iva, total) en pesos enteros."""
    total = int(total)
    if not iva_pct:
        return total, 0, total
    neto = int((Decimal(total) / (1 + Decimal(iva_pct) / 100)).quantize(Decimal("1")))
    return neto, total - neto, total


def _centrar(texto, w):
    return [l.center(w) for l in (textwrap.wrap(texto, w) or [""])]


def texto_boleta(venta, config):
    w = config.columnas
    L = _centrar(config.nombre_negocio, w)
    if config.nombre_jefe:
        L += _centrar(config.nombre_jefe, w)
    if config.rut:
        L += _centrar("RUT: " + config.rut, w)
    if config.direccion:
        L += _centrar(config.direccion, w)
    if config.telefono:
        L += _centrar("Tel: " + config.telefono, w)
    fecha = timezone.localtime(venta.fecha).strftime("%d-%m-%Y %H:%M")
    L += ["-" * w] + _centrar(f"Boleta #{venta.pk}", w) + _centrar(fecha, w)
    if venta.nota:
        L += _centrar(venta.nota, w)
    L.append("-" * w)
    for d in venta.detalles.all():
        L += textwrap.wrap(d.nombre, w) or [""]
        izq = f"  {d.cantidad} x ${fmt(d.precio)}"
        der = f"${fmt(d.subtotal)}"
        L.append(izq + der.rjust(max(1, w - len(izq))))
        for texto in d.contenido_lineas():
            L += textwrap.wrap(texto, w, initial_indent="    - ", subsequent_indent="      ")
    L.append("-" * w)

    def linea(etiqueta, valor):
        der = f"${fmt(valor)}"
        return etiqueta + der.rjust(max(1, w - len(etiqueta)))

    if venta.iva > 0:
        pct = f"{config.iva_pct:f}".rstrip("0").rstrip(".")
        L += [linea("Neto", venta.neto), linea(f"IVA {pct}%", venta.iva)]
    L.append(linea("TOTAL", venta.total))
    if config.mensaje_final:
        L += [""] + _centrar(config.mensaje_final, w)
    return "\n".join(L)
