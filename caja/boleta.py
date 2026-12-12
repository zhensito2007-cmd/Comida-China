"""Cálculo de totales y armado del texto de la boleta (misma lógica que pos.py)."""
import textwrap
from decimal import Decimal

from django.utils import timezone


def calcular_totales(total, iva_pct, incluido=True):
    """Devuelve (neto, impuesto, total) en enteros. Con incluido=True el precio YA trae el impuesto (se separa del total);
    con incluido=False se suma al precio. El impuesto sumado usa solo enteros ((base × pct×10 + 500) // 1000, redondeo
    hacia arriba en la mitad) para que el navegador y el servidor den exactamente el mismo total."""
    total = int(total)
    if not iva_pct:
        return total, 0, total
    if not incluido:
        impuesto = (total * int(Decimal(str(iva_pct)) * 10) + 500) // 1000
        return total, impuesto, total + impuesto
    neto = int((Decimal(total) / (1 + Decimal(iva_pct) / 100)).quantize(Decimal("1")))
    return neto, total - neto, total


def etiqueta_impuesto(venta, config):
    """«IVA 19% incluido» / «IGV 18%» según el impuesto con que se hizo la venta (si es anterior, el configurado)."""
    pct = venta.impuesto_pct or config.iva_pct
    pct = f"{pct:f}".rstrip("0").rstrip(".")
    incluido = venta.impuesto_incluido
    return f"{venta.impuesto_nombre or config.impuesto_nombre} {pct}%" + (" incluido" if incluido else "")


def _centrar(texto, w):
    return [l.center(w) for l in (textwrap.wrap(texto, w) or [""])]


def texto_boleta(venta, config):
    """Comprobante INTERNO de venta (no es una boleta electrónica tributaria)."""
    w = config.columnas
    L = _centrar(config.nombre_negocio, w)
    if config.nombre_jefe:
        L += _centrar(config.nombre_jefe, w)
    if config.rut:
        L += _centrar(f"{config.id_fiscal_etiqueta}: {config.rut}", w)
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
        izq = f"  {d.cantidad} x {config.dinero(d.precio)}"
        der = config.dinero(d.subtotal)
        L.append(izq + der.rjust(max(1, w - len(izq))))
        for texto in d.contenido_lineas():
            L += textwrap.wrap(texto, w, initial_indent="    - ", subsequent_indent="      ")
    L.append("-" * w)

    def linea(etiqueta, valor, signo=""):
        der = config.dinero(valor, signo)
        return etiqueta + der.rjust(max(1, w - len(etiqueta)))

    if venta.descuento:
        L += [linea("Subtotal", venta.subtotal_bruto), linea("Descuento", venta.descuento, "-")]
    if venta.iva > 0:
        L += [linea("Neto" if venta.impuesto_incluido else "Subtotal neto", venta.neto),
              linea(etiqueta_impuesto(venta, config), venta.iva)]
    L.append(linea("TOTAL PAGADO", venta.total))
    if venta.metodo_pago:
        L.append(f"Pago: {venta.metodo_nombre}")
    if config.mensaje_final:
        L += [""] + _centrar(config.mensaje_final, w)
    L += [""] + _centrar("Comprobante interno de venta.", w) + _centrar("No es boleta tributaria.", w)
    return "\n".join(L)
