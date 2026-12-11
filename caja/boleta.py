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
    """Comprobante INTERNO de venta (no es una boleta electrónica tributaria)."""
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
    if config.contacto:
        L += _centrar(config.contacto, w)
    fecha = timezone.localtime(venta.fecha).strftime("%d-%m-%Y %H:%M")
    L += ["-" * w] + _centrar(f"COMPROBANTE DE VENTA N° {venta.pk}", w) + _centrar(fecha, w)
    if venta.anulada:
        anulada = timezone.localtime(venta.anulada_en).strftime("%d-%m-%Y %H:%M")
        L += ["*" * w] + _centrar("*** VENTA ANULADA ***", w) + _centrar(f"Anulada el {anulada}", w)
        if venta.motivo_anulacion:
            L += _centrar("Motivo: " + venta.motivo_anulacion, w)
        L.append("*" * w)
    if venta.cajero_nombre:
        L += _centrar("Atendió: " + venta.cajero_nombre, w)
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

    def linea(etiqueta, valor, signo=""):
        der = f"{signo}${fmt(valor)}"
        return etiqueta + der.rjust(max(1, w - len(etiqueta)))

    if venta.descuento:
        L += [linea("Subtotal", venta.subtotal_bruto), linea("Descuento", venta.descuento, "-")]
    if venta.iva > 0:
        pct = f"{config.iva_pct:f}".rstrip("0").rstrip(".")
        L += [linea("Neto", venta.neto), linea(f"IVA {pct}% incluido", venta.iva)]
    L.append(linea("TOTAL PAGADO", venta.total))
    if venta.metodo_pago:
        L.append(f"Pago: {venta.metodo_nombre}")
    if config.mensaje_final:
        L += [""] + _centrar(config.mensaje_final, w)
    L += [""] + _centrar("Comprobante interno de venta.", w) + _centrar("No es boleta tributaria.", w)
    return "\n".join(L)
