"""Renderizadores: convierten un Documento en lo que entiende el destino.

    texto     → str             (navegador, pruebas): una sola cadena; la alineación pasa a ser espacios y se pierde el tamaño
    escpos    → bytes           (térmicas ESC/POS)
    documento → CargaDocumento  (backends que dibujan ellos mismos, p. ej. impresoras con controlador de Windows/GDI):
                                reciben el Documento neutro entero, con alineación, negrita y tamaño, y deciden cómo pintarlo

Otros lenguajes (CPCL, TSPL, ZPL, propietarios…) se agregan registrando otro renderizador; nada más cambia.
Ambos reparten el documento en las mismas líneas (`lineas_del_documento`), así que no pueden diferir en el contenido."""
import textwrap
import unicodedata
from dataclasses import dataclass

from .documento import Documento, Par, Separador, Texto, Vacia
from .resultados import CodigoError, ErrorImpresion

ESC, GS = b"\x1b", b"\x1d"

CODIFICACIONES = ("cp437", "cp850", "cp858", "cp1252")
# Número de «ESC t n» por codificación según la convención de Epson, que casi todas las térmicas imitan. NO está
# verificado para la LS211 ni para ningún modelo concreto: por eso Impresora.escpos_pagina permite fijar otro número.
PAGINAS_ESCPOS = {"cp437": 0, "cp850": 2, "cp858": 19, "cp1252": 16}


@dataclass(frozen=True)
class PerfilImpresion:
    """Lo que el renderizador necesita saber de la impresora."""
    columnas: int = 32
    codificacion: str = "cp858"
    escpos_pagina: object = None     # None → el de PAGINAS_ESCPOS para la codificación; si no hay, no se envía ESC t
    cortar: bool = True
    avance_final: int = 6            # líneas de papel antes de cortar (igual que el envío USB actual)

    @property
    def pagina(self):
        return self.escpos_pagina if self.escpos_pagina is not None else PAGINAS_ESCPOS.get(self.codificacion)


def _ancho(columnas, grande):
    return max(1, columnas // 2) if grande else columnas


def lineas_del_documento(documento, columnas):
    """[(texto, negrita, grande)] — el reparto en líneas, común a todos los renderizadores."""
    salida = []
    for l in documento.lineas:
        if isinstance(l, Texto):
            w = _ancho(columnas, l.grande)
            if l.envolver:
                trozos = textwrap.wrap(l.texto, w, initial_indent=l.sangria, subsequent_indent=l.sangria_resto)
            else:
                trozos = [l.sangria + l.texto]
            if not trozos and l.conservar_vacio:
                trozos = [""]
            for t in trozos:
                t = t.center(w) if l.alinear == "centro" else t.rjust(w) if l.alinear == "der" else t
                salida.append((t, l.negrita, l.grande))
        elif isinstance(l, Par):
            w = _ancho(columnas, l.grande)
            salida.append((l.izq + l.der.rjust(max(1, w - len(l.izq))), l.negrita, l.grande))
        elif isinstance(l, Separador):
            salida.append((l.caracter * columnas, False, False))
        elif isinstance(l, Vacia):
            salida.append(("", False, False))
    return salida


def codificar(texto, codificacion):
    """Texto → bytes de la página de códigos. Lo que no existe en ella se aproxima sin tilde ("ń"→"n") o se cambia por
    «?»; nunca falla. Los caracteres de control (ESC, GS…) se cambian por espacio: un nombre de producto no puede
    inyectar comandos en la impresora."""
    salida = bytearray()
    for ch in texto:
        if ord(ch) < 32 or ord(ch) == 127:
            salida += b" "
            continue
        try:
            salida += ch.encode(codificacion)
            continue
        except UnicodeEncodeError:
            pass
        base = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        try:
            salida += base.encode(codificacion) if base else b"?"
        except UnicodeEncodeError:
            salida += b"?"
    return bytes(salida)


class Renderizador:
    protocolo = ""
    formato = ""        # «texto» o «bytes»: lo que produce, y lo que debe aceptar el backend

    def render(self, documento, perfil):
        raise NotImplementedError


class RenderizadorTexto(Renderizador):
    protocolo = "texto"
    formato = "texto"

    def render(self, documento, perfil):
        return "\n".join(t for t, _, _ in lineas_del_documento(documento, perfil.columnas))


class RenderizadorEscPos(Renderizador):
    protocolo = "escpos"
    formato = "bytes"

    def render(self, documento, perfil):
        if perfil.codificacion not in CODIFICACIONES:
            raise ErrorImpresion(CodigoError.NO_CONFIGURADA, "La codificación de la impresora no es válida.",
                                 f"codificación={perfil.codificacion!r}")
        b = bytearray(ESC + b"@")                                   # inicializar
        if perfil.pagina is not None:
            b += ESC + b"t" + bytes([int(perfil.pagina)])           # página de códigos
        negrita = grande = False
        for texto, neg, gr in lineas_del_documento(documento, perfil.columnas):
            if neg != negrita:
                b += ESC + b"E" + (b"\x01" if neg else b"\x00")
                negrita = neg
            if gr != grande:
                b += GS + b"!" + (b"\x11" if gr else b"\x00")
                grande = gr
            b += codificar(texto, perfil.codificacion) + b"\n"
        if negrita:
            b += ESC + b"E\x00"
        if grande:
            b += GS + b"!\x00"
        if perfil.avance_final > 0:
            b += ESC + b"d" + bytes([min(255, perfil.avance_final)])      # avanzar papel
        if perfil.cortar:
            b += GS + b"V\x00"                                          # corte (ignorado si no tiene cuchilla)
        return bytes(b)


@dataclass(frozen=True)
class CargaDocumento:
    """Lo que recibe un backend de formato «documento»: el contenido sin aplanar y el perfil de la impresora.
    `perfil.columnas` es solo una referencia de ancho (p. ej. para partir líneas con una fuente monoespaciada); un backend
    que dibuja con el controlador mide el papel real. La codificación y la página de códigos no le sirven."""
    documento: Documento
    perfil: PerfilImpresion


class RenderizadorDocumento(Renderizador):
    """No convierte nada: entrega el Documento tal cual. Es lo que permite un backend que renderice por su cuenta."""
    protocolo = "documento"
    formato = "documento"

    def render(self, documento, perfil):
        return CargaDocumento(documento, perfil)


_RENDERIZADORES = {r.protocolo: r for r in (RenderizadorTexto(), RenderizadorEscPos(), RenderizadorDocumento())}


def registrar_renderizador(renderizador):
    if renderizador.protocolo in _RENDERIZADORES:
        raise ValueError(f"Ya existe un renderizador «{renderizador.protocolo}».")
    _RENDERIZADORES[renderizador.protocolo] = renderizador


def obtener_renderizador(protocolo):
    try:
        return _RENDERIZADORES[protocolo]
    except KeyError:
        raise ErrorImpresion(CodigoError.PROTOCOLO_NO_SOPORTADO, "Este programa no sabe imprimir con ese tipo de impresora.",
                             f"protocolo={protocolo!r}; disponibles: {sorted(_RENDERIZADORES)}")


def protocolos_disponibles():
    return sorted(_RENDERIZADORES)
