"""Backends de impresión para Windows: usan las impresoras INSTALADAS en el sistema (cola del spooler).

Dos backends, porque son dos caminos distintos y cada uno encaja con un formato de la etapa 9.1:

    windows_driver   formato «documento». Dibuja el comprobante con el controlador de la impresora (GDI): fuente
                     monoespaciada, negrita, texto doble, saltos de página. No supone ningún lenguaje de impresora.
    windows_raw      formato «bytes». Entrega al spooler lo que haya producido el renderizador (p. ej. ESC/POS) SIN
                     que el controlador lo procese (tipo de datos «RAW»). Solo vale si la impresora entiende esos bytes.

La impresora se elige con `Impresora.parametros["impresora"]` (nombre tal como aparece en Windows; `listar_destinos()`
los ofrece). El backend de documento admite además `parametros["fuente"]` (por defecto «Courier New»).

Qué garantiza y qué no: si Windows acepta el trabajo, el resultado es ACEPTADO_SPOOLER, nunca «impreso». La
documentación de Microsoft avisa de que incluso JOB_STATUS_PRINTED/COMPLETE significan «enviado a la impresora», no
«salió el papel». Antes de enviar se consulta el estado que Windows informa (desconectada, en pausa, sin papel…); es
orientativo: un controlador genérico puede no informarlo, y su ausencia no prueba que la impresora esté lista.

Requiere pywin32 (`pip install -r requirements-web.txt` lo instala solo en Windows). Se importa de forma diferida: en
otros sistemas, o sin pywin32, el resto del programa funciona y estos backends responden con un error claro.

IMPORTANTE: este código se probó con módulos simulados (sin Windows ni impresora). Las llamadas a pywin32 siguen la
API documentada, pero lo que haga cada controlador real solo se comprueba en Windows."""
import sys
from types import SimpleNamespace

from .base import Backend, registrar_backend
from .renderizadores import CargaDocumento, lineas_del_documento
from .resultados import (CodigoError, Destino, Diagnostico, ErrorImpresion, EstadoImpresora, EstadoTrabajo,
                         ResultadoEnvio, clasificar_excepcion)

# Estados de impresora que informa Windows (PRINTER_STATUS_*, winspool.h) que impiden imprimir ahora, y cómo decirlo.
_BITS_NO_LISTA = (
    (0x00000080, "está desconectada o fuera de línea"),      # OFFLINE
    (0x00001000, "no está disponible"),                      # NOT_AVAILABLE
    (0x00000001, "está en pausa"),                           # PAUSED
    (0x00000010, "no tiene papel"),                          # PAPER_OUT
    (0x00000008, "tiene un atasco de papel"),                # PAPER_JAM
    (0x00000040, "tiene un problema con el papel"),          # PAPER_PROBLEM
    (0x00400000, "tiene la tapa abierta"),                   # DOOR_OPEN
    (0x00100000, "necesita que alguien intervenga"),         # USER_INTERVENTION
    (0x00000002, "informa un error"),                        # ERROR
    (0x00200000, "se quedó sin memoria"),                    # OUT_OF_MEMORY
    (0x00000004, "se está eliminando"),                      # PENDING_DELETION
)
_OFFLINE, _NOT_AVAILABLE, _PAPER_OUT, _DOOR_OPEN = 0x80, 0x1000, 0x10, 0x400000

# Códigos de error de Windows (winerror.h)
_SIN_PERMISOS = {5}                                          # ACCESS_DENIED
_NO_INSTALADA = {2, 3, 1801}                                 # FILE/PATH_NOT_FOUND, INVALID_PRINTER_NAME
_SERVIDOR_INACCESIBLE = {53, 1722}                           # BAD_NETPATH, RPC_S_SERVER_UNAVAILABLE

FUENTE_POR_DEFECTO = "Courier New"
PUNTOS_BASE = 10          # tamaño máximo del texto normal; se reduce si no caben las columnas en el ancho del papel
PIXELES_MINIMOS = 6


def _es_windows():
    return sys.platform == "win32"


def _win32(gdi=False):
    """Las bibliotecas de Windows, importadas al usarlas. Lanza ErrorImpresion si no se puede."""
    try:
        import pywintypes
        import win32print
        ns = SimpleNamespace(win32print=win32print, error=pywintypes.error)
        if gdi:
            import win32con
            import win32ui
            ns.win32ui, ns.win32con = win32ui, win32con
        return ns
    except ImportError as e:
        if not _es_windows():
            raise ErrorImpresion(CodigoError.BACKEND_NO_DISPONIBLE, "Este tipo de conexión solo funciona en Windows.",
                                 f"plataforma={sys.platform}")
        raise ErrorImpresion(CodigoError.BACKEND_NO_DISPONIBLE,
                             "Falta instalar pywin32 (ejecuta «pip install -r requirements-web.txt»).", str(e))


def _traducir(w, e, nombre, accion):
    """Cualquier excepción → ErrorImpresion con un mensaje que la persona pueda entender."""
    if isinstance(e, ErrorImpresion):
        return e
    if isinstance(e, w.error):
        codigo = e.args[0] if e.args and isinstance(e.args[0], int) else None
        detalle = f"{accion}: " + " | ".join(str(a) for a in e.args)
        if codigo in _SIN_PERMISOS:
            return ErrorImpresion(CodigoError.SIN_PERMISOS,
                                  f"Windows no permite a esta cuenta usar la impresora «{nombre}».", detalle, False)
        if codigo in _NO_INSTALADA:
            return ErrorImpresion(CodigoError.DESTINO_NO_ENCONTRADO,
                                  f"La impresora «{nombre}» no está instalada en este equipo.", detalle, False)
        if codigo in _SERVIDOR_INACCESIBLE:
            return ErrorImpresion(CodigoError.DESTINO_NO_ENCONTRADO,
                                  f"No se pudo conectar con el equipo que comparte la impresora «{nombre}».", detalle, True)
        return ErrorImpresion(CodigoError.ENVIO_FALLIDO, f"Windows no pudo enviar el trabajo a «{nombre}».", detalle, True)
    gdi = getattr(getattr(w, "win32ui", None), "error", None)
    if isinstance(gdi, type) and isinstance(e, gdi):
        return ErrorImpresion(CodigoError.ENVIO_FALLIDO, f"El controlador de «{nombre}» no pudo imprimir.",
                              f"{accion}: {e}", True)
    return clasificar_excepcion(e)


def _nombre_de(item):
    """Nombre de impresora dentro de lo que devuelve EnumPrinters (tupla en nivel 1, dict en otros niveles)."""
    if isinstance(item, dict):
        return item.get("pPrinterName") or item.get("Name")
    if isinstance(item, (tuple, list)) and len(item) >= 3:
        return item[2]
    return None


class _BackendWindows(Backend):
    niveles = (EstadoTrabajo.ENVIADO, EstadoTrabajo.ACEPTADO_SPOOLER)
    gdi = False

    # ---- configuración
    @staticmethod
    def _nombre(impresora):
        p = impresora.parametros if isinstance(impresora.parametros, dict) else {}
        return str(p.get("impresora") or "").strip()

    def validar_parametros(self, parametros):
        if not isinstance(parametros, dict):
            return ["los parámetros no son válidos"]
        problemas = []
        nombre = parametros.get("impresora")
        if not isinstance(nombre, str) or not nombre.strip():
            problemas.append("falta elegir la impresora de Windows")
        elif len(nombre) > 200:
            problemas.append("el nombre de la impresora es demasiado largo")
        fuente = parametros.get("fuente", FUENTE_POR_DEFECTO)
        if self.gdi and (not isinstance(fuente, str) or not fuente.strip()):
            problemas.append("la fuente no es válida")
        return problemas

    # ---- impresoras instaladas
    def listar_destinos(self):
        """Impresoras instaladas en Windows (nombre exacto como aparece allí). Lanza ErrorImpresion si no se puede."""
        w = _win32()
        try:
            try:
                predeterminada = w.win32print.GetDefaultPrinter()
            except Exception:                       # no hay predeterminada: no es un error
                predeterminada = None
            flags = w.win32print.PRINTER_ENUM_LOCAL | w.win32print.PRINTER_ENUM_CONNECTIONS
            crudos = w.win32print.EnumPrinters(flags, None, 1)
        except Exception as e:
            raise _traducir(w, e, "", "EnumPrinters")
        nombres = sorted({n for n in map(_nombre_de, crudos) if isinstance(n, str) and n}, key=str.lower)
        return [Destino(n, n + (" (predeterminada de Windows)" if n == predeterminada else "")) for n in nombres]

    # ---- estado
    def _abrir(self, w, nombre):
        try:
            return w.win32print.OpenPrinter(nombre)
        except Exception as e:
            raise _traducir(w, e, nombre, "OpenPrinter")

    @staticmethod
    def _cerrar(w, h):
        try:
            w.win32print.ClosePrinter(h)
        except Exception:
            pass

    @staticmethod
    def _flags(w, h):
        """Estado que informa Windows (entero) o None si no se puede leer. No bloquea nada por sí solo."""
        try:
            return int(w.win32print.GetPrinter(h, 2)["Status"])
        except Exception:
            return None

    @staticmethod
    def _problemas(flags):
        return [texto for bit, texto in _BITS_NO_LISTA if flags and flags & bit]

    def _exigir_lista(self, w, h, nombre):
        flags = self._flags(w, h)
        problemas = self._problemas(flags)
        if problemas:
            raise ErrorImpresion(CodigoError.IMPRESORA_NO_LISTA, f"La impresora «{nombre}» {problemas[0]}.",
                                 f"Estado de Windows 0x{flags:08x}: " + "; ".join(problemas), True)

    def consultar_estado(self, impresora):
        """Solo afirma lo que Windows informa. Que no haya avisos NO se presenta como «en línea» ni «con papel»."""
        w, nombre = _win32(), self._nombre(impresora)
        h = self._abrir(w, nombre)
        try:
            flags = self._flags(w, h)
        finally:
            self._cerrar(w, h)
        if flags is None:
            return EstadoImpresora(detalle="Windows no informó el estado de la impresora.")
        return EstadoImpresora(
            en_linea=False if flags & (_OFFLINE | _NOT_AVAILABLE) else None,
            sin_papel=True if flags & _PAPER_OUT else None,
            tapa_abierta=True if flags & _DOOR_OPEN else None,
            detalle=f"Estado de Windows 0x{flags:08x}" + (": " + "; ".join(self._problemas(flags)) if self._problemas(flags) else ""))

    def probar_conexion(self, impresora):
        """Comprueba que Windows conoce la impresora y la puede abrir. No imprime y no prueba la conexión física."""
        nombre = self._nombre(impresora)
        try:
            w = _win32()
            h = self._abrir(w, nombre)
            try:
                flags = self._flags(w, h)
            finally:
                self._cerrar(w, h)
        except ErrorImpresion as e:
            return Diagnostico(False, e.mensaje, (e.detalle,) if e.detalle else ())
        problemas = self._problemas(flags)
        if problemas:
            return Diagnostico(False, f"La impresora «{nombre}» {problemas[0]}.", tuple(problemas))
        aviso = "" if flags is not None else " Windows no informó su estado."
        return Diagnostico(True, f"Windows reconoce «{nombre}». No se puede confirmar que esté encendida ni que tenga "
                                 f"papel hasta imprimir.{aviso}")


class BackendWindowsRaw(_BackendWindows):
    """Bytes al spooler, sin pasar por el controlador. Sirve para cualquier lenguaje que la impresora entienda."""
    clave = "windows_raw"
    nombre = "Impresora instalada en Windows (datos directos)"
    formatos = ("bytes",)

    def enviar(self, impresora, carga, nombre_trabajo=""):
        nombre = self._nombre(impresora)
        if not isinstance(carga, (bytes, bytearray)):
            raise ErrorImpresion(CodigoError.FORMATO_INCOMPATIBLE, "Esa conexión espera datos para la impresora.",
                                 f"recibió {type(carga).__name__}")
        datos = bytes(carga)
        w = _win32()
        h = self._abrir(w, nombre)
        trabajo = None
        try:
            self._exigir_lista(w, h, nombre)
            trabajo = w.win32print.StartDocPrinter(h, 1, (nombre_trabajo or "Comprobante", None, "RAW"))
            w.win32print.StartPagePrinter(h)
            escritos = w.win32print.WritePrinter(h, datos)
            if escritos != len(datos):
                raise ErrorImpresion(CodigoError.ENVIO_FALLIDO, "Windows no recibió el comprobante completo.",
                                     f"WritePrinter escribió {escritos} de {len(datos)} bytes", True)
            w.win32print.EndPagePrinter(h)
            w.win32print.EndDocPrinter(h)
        except Exception as e:
            self._cancelar(w, h, trabajo)
            raise _traducir(w, e, nombre, "envío al spooler")
        finally:
            self._cerrar(w, h)
        return ResultadoEnvio(EstadoTrabajo.ACEPTADO_SPOOLER, f"cola «{nombre}», {len(datos)} bytes", str(trabajo))

    @staticmethod
    def _cancelar(w, h, trabajo):
        """Si el envío se cortó a medias, borra el trabajo parcial para que no salga un comprobante incompleto."""
        if trabajo is None:
            return
        for accion in (lambda: w.win32print.SetJob(h, trabajo, 0, None, 5),        # 5 = JOB_CONTROL_DELETE
                       lambda: w.win32print.EndDocPrinter(h)):
            try:
                accion()
            except Exception:
                pass


class _Fuentes:
    """Fuentes de un trabajo (normal/negrita × normal/doble), con el tamaño que hace caber las columnas en el papel."""

    def __init__(self, w, dc, nombre_fuente, columnas, ancho_px, dpi_y):
        self.w, self.dc, self.nombre, self.cache = w, dc, nombre_fuente, {}
        self.px = self._ajustar(columnas, ancho_px, round(PUNTOS_BASE * dpi_y / 72))

    def _crear(self, px, negrita):
        f = self.w.win32ui.CreateFont({"name": self.nombre, "height": -px, "weight": 700 if negrita else 400})
        self.dc.SelectObject(f)
        return f

    def _ajustar(self, columnas, ancho_px, px):
        for _ in range(60):
            self._crear(px, False)
            ancho = self.dc.GetTextExtent("0" * columnas)[0]
            if ancho <= ancho_px:
                return px
            nuevo = int(px * ancho_px / ancho)
            px = nuevo if nuevo < px else px - 1
            if px < PIXELES_MINIMOS:
                break
        raise ErrorImpresion(CodigoError.ENVIO_FALLIDO,
                             f"El papel de esa impresora es demasiado angosto para {columnas} caracteres por línea.",
                             f"ancho imprimible={ancho_px} px")

    def obtener(self, negrita, grande):
        """(fuente, alto de línea). Deja la fuente seleccionada."""
        clave = (bool(negrita), bool(grande))
        if clave not in self.cache:
            f = self._crear(self.px * (2 if grande else 1), negrita)
            self.cache[clave] = (f, max(1, self.dc.GetTextExtent("Ag")[1]))
        f, alto = self.cache[clave]
        self.dc.SelectObject(f)
        return f, alto


class BackendWindowsDriver(_BackendWindows):
    """Dibuja el documento con el controlador de la impresora (GDI): no supone ningún lenguaje de impresora."""
    clave = "windows_driver"
    nombre = "Impresora instalada en Windows (controlador)"
    formatos = ("documento",)
    gdi = True

    def enviar(self, impresora, carga, nombre_trabajo=""):
        nombre = self._nombre(impresora)
        if not isinstance(carga, CargaDocumento):
            raise ErrorImpresion(CodigoError.FORMATO_INCOMPATIBLE, "Esa conexión espera el documento del comprobante.",
                                 f"recibió {type(carga).__name__}")
        fuente = str((impresora.parametros or {}).get("fuente") or FUENTE_POR_DEFECTO).strip()
        w = _win32(gdi=True)
        h = self._abrir(w, nombre)                       # comprueba que existe y lee el estado antes de dibujar
        try:
            self._exigir_lista(w, h, nombre)
        finally:
            self._cerrar(w, h)
        dc, iniciado, terminado = None, False, False
        try:
            dc = w.win32ui.CreateDC()
            dc.CreatePrinterDC(nombre)
            ancho = dc.GetDeviceCaps(w.win32con.HORZRES)
            alto = dc.GetDeviceCaps(w.win32con.VERTRES)
            fuentes = _Fuentes(w, dc, fuente, carga.perfil.columnas, ancho, dc.GetDeviceCaps(w.win32con.LOGPIXELSY))
            dc.StartDoc(nombre_trabajo or "Comprobante")
            iniciado = True
            dc.StartPage()
            y = 0
            for texto, negrita, grande in lineas_del_documento(carga.documento, carga.perfil.columnas):
                f, alto_linea = fuentes.obtener(negrita, grande)
                if y > 0 and y + alto_linea > alto:        # no cabe: página nueva
                    dc.EndPage()
                    dc.StartPage()
                    y = 0
                    fuentes.obtener(negrita, grande)       # por si el controlador reinicia la fuente de la página
                if texto.strip():
                    dc.TextOut(0, y, texto)
                y += alto_linea
            dc.EndPage()
            dc.EndDoc()
            terminado = True
        except Exception as e:
            if iniciado and not terminado:
                try:
                    dc.AbortDoc()
                except Exception:
                    pass
            raise _traducir(w, e, nombre, "impresión con el controlador")
        finally:
            if dc is not None:
                try:
                    dc.DeleteDC()
                except Exception:
                    pass
        return ResultadoEnvio(EstadoTrabajo.ACEPTADO_SPOOLER, f"cola «{nombre}», controlador, fuente {fuente}")


for _backend in (BackendWindowsRaw(), BackendWindowsDriver()):
    registrar_backend(_backend, reemplazar=True)
