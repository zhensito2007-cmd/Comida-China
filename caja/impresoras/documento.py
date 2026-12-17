"""Documento neutro: el contenido de un comprobante como líneas con atributos, sin anchos, bytes ni protocolo.

No sabe nada de la impresora: cada renderizador lo reparte en las columnas que tenga el papel. Es serializable
(a_dict / desde_dict) para que, si algún día otro dispositivo imprime, reciba el documento y no el HTML."""
from dataclasses import asdict, dataclass

from django.utils import timezone

from ..boleta import etiqueta_impuesto

ALINEACIONES = ("izq", "centro", "der")


@dataclass(frozen=True)
class Texto:
    """Un párrafo. Se parte en varias líneas si no cabe."""
    texto: str
    alinear: str = "izq"
    negrita: bool = False
    grande: bool = False            # doble ancho y alto: caben la mitad de columnas
    sangria: str = ""               # prefijo de la primera línea (p. ej. "    - ")
    sangria_resto: str = ""         # prefijo de las siguientes
    conservar_vacio: bool = True    # un texto vacío deja una línea en blanco (False: no deja nada)
    envolver: bool = True           # False: una sola línea, aunque no quepa (como hacía el comprobante actual con «Pago:»)


@dataclass(frozen=True)
class Par:
    """Etiqueta a la izquierda y valor pegado a la derecha, en una sola línea (precios, totales)."""
    izq: str
    der: str
    negrita: bool = False
    grande: bool = False


@dataclass(frozen=True)
class Separador:
    caracter: str = "-"


@dataclass(frozen=True)
class Vacia:
    pass


_TIPOS = {"texto": Texto, "par": Par, "separador": Separador, "vacia": Vacia}
_NOMBRES = {clase: nombre for nombre, clase in _TIPOS.items()}


@dataclass(frozen=True)
class Documento:
    lineas: tuple = ()

    def a_dict(self):
        return {"lineas": [{"tipo": _NOMBRES[type(l)], **asdict(l)} for l in self.lineas]}

    @classmethod
    def desde_dict(cls, datos):
        lineas = []
        for d in datos["lineas"]:
            d = dict(d)
            lineas.append(_TIPOS[d.pop("tipo")](**d))
        return cls(tuple(lineas))


def documento_comprobante(venta, config):
    """El comprobante INTERNO de venta (no es una boleta tributaria) como Documento.

    Mismo contenido que `boleta.texto_boleta`: los montos, descuentos e impuestos salen de la propia venta (lo que se
    guardó al cobrar), así que reimprimir una venta antigua muestra lo mismo aunque hoy cambie la configuración.
    Los datos del negocio (nombre, dirección, mensaje final) son los actuales, igual que en la pantalla."""
    L = []

    def centrado(texto):
        L.append(Texto(texto, "centro"))

    centrado(config.nombre_negocio)
    if config.nombre_jefe:
        centrado(config.nombre_jefe)
    if config.rut:
        centrado(f"{config.id_fiscal_etiqueta}: {config.rut}")
    if config.direccion:
        centrado(config.direccion)
    if config.telefono:
        centrado("Tel: " + config.telefono)
    if config.contacto:
        centrado(config.contacto)
    fecha = timezone.localtime(venta.fecha).strftime("%d-%m-%Y %H:%M")
    L += [Separador("-"), Texto(f"COMPROBANTE DE VENTA N° {venta.pk}", "centro"), Texto(fecha, "centro")]
    if venta.anulada:
        anulada = timezone.localtime(venta.anulada_en).strftime("%d-%m-%Y %H:%M")
        L += [Separador("*"), Texto("*** VENTA ANULADA ***", "centro"), Texto(f"Anulada el {anulada}", "centro")]
        if venta.motivo_anulacion:
            centrado("Motivo: " + venta.motivo_anulacion)
        L.append(Separador("*"))
    if venta.cajero_nombre:
        centrado("Atendió: " + venta.cajero_nombre)
    if venta.nota:
        centrado(venta.nota)
    L.append(Separador("-"))
    for d in venta.detalles.all():
        L.append(Texto(d.nombre))
        L.append(Par(f"  {d.cantidad} x {config.dinero(d.precio)}", config.dinero(d.subtotal)))
        for texto in d.contenido_lineas():
            L.append(Texto(texto, sangria="    - ", sangria_resto="      ", conservar_vacio=False))
    L.append(Separador("-"))
    if venta.descuento:
        L += [Par("Subtotal", config.dinero(venta.subtotal_bruto)), Par("Descuento", config.dinero(venta.descuento, "-"))]
    if venta.iva > 0:
        L += [Par("Neto" if venta.impuesto_incluido else "Subtotal neto", config.dinero(venta.neto)),
              Par(etiqueta_impuesto(venta, config), config.dinero(venta.iva))]
    L.append(Par("TOTAL PAGADO", config.dinero(venta.total)))
    if venta.metodo_pago:
        L.append(Texto(f"Pago: {venta.metodo_nombre}", envolver=False))
    if config.mensaje_final:
        L += [Vacia(), Texto(config.mensaje_final, "centro")]
    L += [Vacia(), Texto("Comprobante interno de venta.", "centro"), Texto("No es boleta tributaria.", "centro")]
    return Documento(tuple(L))
