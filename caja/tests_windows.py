"""Etapa 9.2: backends de impresión para Windows.

SIMULADAS (todas, salvo la última clase): sustituyen pywin32 por un «Windows de mentira» (`MundoWindows`). Corren en
cualquier sistema, sin impresora, y demuestran la lógica de este código: qué llama, en qué orden, cómo clasifica los
errores y qué dice del resultado. NO demuestran qué hace el controlador de una impresora real.

REALES (solo en Windows con pywin32; si no, se omiten): `WindowsRealSoloLecturaTests` consulta las impresoras instaladas
de verdad, sin imprimir nada."""
import sys
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.test import TestCase

from .impresoras import base, renderizadores, servicio, windows
from .impresoras.documento import Documento, Par, Separador, Texto, Vacia, documento_comprobante
from .impresoras.renderizadores import (CargaDocumento, PerfilImpresion, RenderizadorEscPos, lineas_del_documento)
from .impresoras.resultados import CodigoError, ErrorImpresion, EstadoTrabajo
from .impresoras.windows import BackendWindowsDriver, BackendWindowsRaw
from .models import Config, DetalleVenta, Impresora, TrabajoImpresion, Venta
from .tests_impresoras import hacer_venta

# estados de Windows (PRINTER_STATUS_*)
PAUSADA, ERROR, PAPEL_AGOTADO, DESCONECTADA, TAPA_ABIERTA, NO_DISPONIBLE = 0x1, 0x2, 0x10, 0x80, 0x400000, 0x1000


class ErrorWin(Exception):
    """Hace de pywintypes.error: args = (código, función, mensaje)."""


class ErrorGdi(Exception):
    """Hace de win32ui.error."""


class FuenteFalsa:
    def __init__(self, datos):
        self.datos = datos
        self.alto = abs(datos["height"])


class DCFalso:
    def __init__(self, mundo):
        self.m, self.fuente = mundo, None

    def _falla(self, metodo):
        if metodo in self.m.fallos_dc:
            raise self.m.fallos_dc[metodo]

    def CreatePrinterDC(self, nombre):
        self.m.eventos.append(("CreatePrinterDC", nombre))
        if nombre not in self.m.impresoras:
            raise ErrorGdi("CreateDC failed")

    def GetDeviceCaps(self, cap):
        return {8: self.m.ancho, 10: self.m.alto, 90: self.m.dpi}[cap]       # HORZRES, VERTRES, LOGPIXELSY

    def CreateFont(self, datos):
        return FuenteFalsa(datos)

    def SelectObject(self, f):
        self.fuente = f

    def GetTextExtent(self, texto):                                          # monoespaciada: ancho = 0,6 × alto
        return (int(len(texto) * 0.6 * self.fuente.alto), self.fuente.alto + 2)

    def TextOut(self, x, y, texto):
        self._falla("TextOut")
        self.m.dibujado.append((x, y, texto, self.fuente.datos["name"], self.fuente.datos["height"],
                                self.fuente.datos["weight"], self.m.paginas))

    def StartDoc(self, nombre):
        self.m.eventos.append(("StartDoc", nombre))

    def StartPage(self):
        self.m.paginas += 1
        self.m.eventos.append(("StartPage",))

    def EndPage(self):
        self.m.eventos.append(("EndPage",))

    def EndDoc(self):
        self.m.eventos.append(("EndDoc",))

    def AbortDoc(self):
        self.m.eventos.append(("AbortDoc",))

    def DeleteDC(self):
        self.m.eventos.append(("DeleteDC",))


class MundoWindows:
    """Un Windows simulado: impresoras instaladas con su estado, y un registro de todo lo que se le pidió."""

    def __init__(self, impresoras=None, predeterminada="Oficina", ancho=384, alto=800, dpi=203):
        self.impresoras = {"POS-58": 0, "Oficina": 0} if impresoras is None else dict(impresoras)
        self.predeterminada, self.ancho, self.alto, self.dpi = predeterminada, ancho, alto, dpi
        self.fallos, self.fallos_dc = {}, {}
        self.sin_estado, self.escrito_parcial = False, False
        self.eventos, self.escritos, self.dibujado, self.paginas = [], [], [], 0
        mundo = self

        class Spooler:
            PRINTER_ENUM_LOCAL, PRINTER_ENUM_CONNECTIONS = 2, 4

            def _llama(self, nombre, *a):
                mundo.eventos.append((nombre,) + a)
                if nombre in mundo.fallos:
                    raise mundo.fallos[nombre]

            def GetDefaultPrinter(self):
                if not mundo.predeterminada:
                    raise ErrorWin(1801, "GetDefaultPrinter", "sin predeterminada")
                return mundo.predeterminada

            def EnumPrinters(self, flags, nombre, nivel):
                self._llama("EnumPrinters", flags, nivel)
                return [(0, f"{n},Controlador,", n, "") for n in mundo.impresoras]

            def OpenPrinter(self, nombre):
                self._llama("OpenPrinter", nombre)
                if nombre not in mundo.impresoras:
                    raise ErrorWin(1801, "OpenPrinter", "El nombre de la impresora no es válido.")
                return nombre

            def GetPrinter(self, h, nivel):
                mundo.eventos.append(("GetPrinter", nivel))
                if mundo.sin_estado:
                    raise ErrorWin(5, "GetPrinter", "Acceso denegado")
                return {"Status": mundo.impresoras[h], "pPrinterName": h}

            def StartDocPrinter(self, h, nivel, info):
                self._llama("StartDocPrinter", nivel, info)
                return 42

            def StartPagePrinter(self, h):
                self._llama("StartPagePrinter")

            def WritePrinter(self, h, datos):
                self._llama("WritePrinter", len(datos))
                mundo.escritos.append(datos)
                return len(datos) - 1 if mundo.escrito_parcial else len(datos)

            def EndPagePrinter(self, h):
                self._llama("EndPagePrinter")

            def EndDocPrinter(self, h):
                self._llama("EndDocPrinter")

            def SetJob(self, h, trabajo, nivel, info, comando):
                self._llama("SetJob", trabajo, comando)

            def ClosePrinter(self, h):
                mundo.eventos.append(("ClosePrinter", h))

        class Ui:
            error = ErrorGdi

            def CreateDC(self):
                return DCFalso(mundo)

            def CreateFont(self, datos):
                mundo.eventos.append(("CreateFont", datos["height"]))
                return FuenteFalsa(datos)

        self.ns = SimpleNamespace(win32print=Spooler(), win32ui=Ui(), win32con=SimpleNamespace(HORZRES=8, VERTRES=10, LOGPIXELSY=90), error=ErrorWin)

    def nombres(self):
        return [e[0] for e in self.eventos]

    def parchear(self):
        return mock.patch.object(windows, "_win32", side_effect=lambda gdi=False: self.ns)


def impresora_win(backend, nombre="POS-58", protocolo=None, **parametros):
    return SimpleNamespace(backend=backend, parametros={"impresora": nombre, **parametros},
                           protocolo=protocolo or ("escpos" if backend == "windows_raw" else "documento"))


def carga_doc(*lineas, columnas=32):
    return CargaDocumento(Documento(tuple(lineas)), PerfilImpresion(columnas=columnas))


# ---------------------------------------------------------------- registro y compatibilidad (simulado)
class RegistroYCompatibilidadTests(TestCase):
    def test_los_dos_backends_estan_registrados(self):
        self.assertIsInstance(base.obtener_backend("windows_raw"), BackendWindowsRaw)
        self.assertIsInstance(base.obtener_backend("windows_driver"), BackendWindowsDriver)

    def test_formatos_y_niveles_declarados(self):
        raw, drv = base.obtener_backend("windows_raw"), base.obtener_backend("windows_driver")
        self.assertEqual((raw.formatos, drv.formatos), (("bytes",), ("documento",)))
        for b in (raw, drv):                 # puede decir «enviado» o «aceptado por el spooler»; nunca «confirmado»
            self.assertEqual(b.niveles, (EstadoTrabajo.ENVIADO, EstadoTrabajo.ACEPTADO_SPOOLER))
            self.assertNotIn(EstadoTrabajo.CONFIRMADO, b.niveles)

    def test_cada_backend_encaja_con_su_renderizador(self):
        formato = lambda p: renderizadores.obtener_renderizador(p).formato
        self.assertIn(formato("escpos"), base.obtener_backend("windows_raw").formatos)
        self.assertIn(formato("documento"), base.obtener_backend("windows_driver").formatos)
        self.assertNotIn(formato("texto"), base.obtener_backend("windows_raw").formatos + base.obtener_backend("windows_driver").formatos)

    def test_validacion_de_parametros(self):
        for b in (BackendWindowsRaw(), BackendWindowsDriver()):
            self.assertEqual(b.validar_parametros({"impresora": "POS-58"}), [])
            for malo in ({}, {"impresora": ""}, {"impresora": "   "}, {"impresora": 5}, {"impresora": "x" * 201}, None, []):
                self.assertTrue(b.validar_parametros(malo), malo)
        self.assertTrue(BackendWindowsDriver().validar_parametros({"impresora": "P", "fuente": " "}))
        self.assertEqual(BackendWindowsRaw().validar_parametros({"impresora": "P", "fuente": " "}), [])   # la fuente solo importa en GDI

    def test_sin_windows_el_error_es_claro_y_no_rompe_el_resto(self):
        with mock.patch.dict(sys.modules, {"pywintypes": None, "win32print": None}):
            with mock.patch.object(windows, "_es_windows", return_value=False):
                with self.assertRaises(ErrorImpresion) as cm:
                    windows._win32()
                self.assertEqual(cm.exception.codigo, CodigoError.BACKEND_NO_DISPONIBLE)
                self.assertIn("solo funciona en Windows", cm.exception.mensaje)
            with mock.patch.object(windows, "_es_windows", return_value=True):
                with self.assertRaises(ErrorImpresion) as cm:
                    windows._win32()
                self.assertIn("pywin32", cm.exception.mensaje)
            with self.assertRaises(ErrorImpresion):
                BackendWindowsRaw().listar_destinos()


# ---------------------------------------------------------------- selección de impresora (simulado)
class SeleccionDeImpresoraTests(TestCase):
    def test_lista_las_instaladas_ordenadas_y_marca_la_predeterminada(self):
        m = MundoWindows({"zebra": 0, "POS-58": 0, "Oficina": 0}, predeterminada="POS-58")
        with m.parchear():
            destinos = BackendWindowsRaw().listar_destinos()
        self.assertEqual([d.id for d in destinos], ["Oficina", "POS-58", "zebra"])
        self.assertEqual([d.nombre for d in destinos],
                         ["Oficina", "POS-58 (predeterminada de Windows)", "zebra"])
        self.assertIn(("EnumPrinters", 6, 1), m.eventos)           # LOCAL | CONNECTIONS, nivel 1

    def test_sin_impresoras_ni_predeterminada(self):
        with MundoWindows({}, predeterminada=None).parchear():
            self.assertEqual(BackendWindowsDriver().listar_destinos(), [])

    def test_acepta_la_forma_de_diccionario(self):
        m = MundoWindows()
        m.ns.win32print.EnumPrinters = lambda *a: [{"pPrinterName": "A"}, {"Name": "B"}, "basura", (1, 2)]
        with m.parchear():
            self.assertEqual([d.id for d in BackendWindowsRaw().listar_destinos()], ["A", "B"])

    def test_un_fallo_al_listar_es_un_error_clasificado(self):
        m = MundoWindows()
        m.fallos["EnumPrinters"] = ErrorWin(1722, "EnumPrinters", "servidor RPC no disponible")
        with m.parchear():
            with self.assertRaises(ErrorImpresion) as cm:
                BackendWindowsRaw().listar_destinos()
        self.assertEqual(cm.exception.codigo, CodigoError.DESTINO_NO_ENCONTRADO)

    def test_la_impresora_elegida_es_la_que_recibe_el_trabajo(self):
        m = MundoWindows()
        with m.parchear():
            BackendWindowsRaw().enviar(impresora_win("windows_raw", "Oficina"), b"x", "Comprobante N° 7")
        self.assertIn(("OpenPrinter", "Oficina"), m.eventos)
        self.assertNotIn(("OpenPrinter", "POS-58"), m.eventos)


# ---------------------------------------------------------------- windows_raw (simulado)
class WindowsRawTests(TestCase):
    def enviar(self, m, datos=b"\x1b@Hola\n", **kw):
        with m.parchear():
            return BackendWindowsRaw().enviar(impresora_win("windows_raw", **kw), datos, "Comprobante N° 5")

    def test_entrega_los_bytes_tal_cual_como_raw_y_en_orden(self):
        m = MundoWindows()
        r = self.enviar(m, b"\x1b@Hola\n\x1dV\x00")
        self.assertEqual(m.escritos, [b"\x1b@Hola\n\x1dV\x00"])
        self.assertIn(("StartDocPrinter", 1, ("Comprobante N° 5", None, "RAW")), m.eventos)
        self.assertEqual([n for n in m.nombres() if n != "GetPrinter"],
                         ["OpenPrinter", "StartDocPrinter", "StartPagePrinter", "WritePrinter", "EndPagePrinter",
                          "EndDocPrinter", "ClosePrinter"])
        self.assertEqual((r.nivel, r.referencia), (EstadoTrabajo.ACEPTADO_SPOOLER, "42"))

    def test_aceptado_por_windows_nunca_es_confirmado(self):
        r = self.enviar(MundoWindows())
        self.assertNotEqual(r.nivel, EstadoTrabajo.CONFIRMADO)
        self.assertIn("no confirma", r.nivel.mensaje_usuario)

    def test_impresora_inexistente(self):
        m = MundoWindows()
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m, nombre="No existe")
        self.assertEqual(cm.exception.codigo, CodigoError.DESTINO_NO_ENCONTRADO)
        self.assertIn("«No existe» no está instalada", cm.exception.mensaje)
        self.assertEqual(m.escritos, [])

    def test_sin_permisos(self):
        m = MundoWindows()
        m.fallos["OpenPrinter"] = ErrorWin(5, "OpenPrinter", "Acceso denegado.")
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m)
        self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.SIN_PERMISOS, False))

    def test_servidor_de_impresion_inaccesible_se_puede_reintentar(self):
        m = MundoWindows()
        m.fallos["OpenPrinter"] = ErrorWin(1722, "OpenPrinter", "El servidor RPC no está disponible.")
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m)
        self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.DESTINO_NO_ENCONTRADO, True))

    def test_impresora_no_lista_segun_windows(self):
        casos = ((DESCONECTADA, "desconectada"), (PAUSADA, "en pausa"), (PAPEL_AGOTADO, "no tiene papel"),
                 (TAPA_ABIERTA, "tapa abierta"), (NO_DISPONIBLE, "no está disponible"), (ERROR, "error"))
        for estado, texto in casos:
            m = MundoWindows({"POS-58": estado})
            with self.assertRaises(ErrorImpresion) as cm:
                self.enviar(m)
            self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.IMPRESORA_NO_LISTA, True), texto)
            self.assertIn(texto, cm.exception.mensaje)
            self.assertEqual(m.escritos, [], texto)                          # no se envió nada
            self.assertIn(("ClosePrinter", "POS-58"), m.eventos, texto)      # y se cerró la impresora

    def test_si_windows_no_informa_el_estado_se_imprime_igual(self):
        m = MundoWindows()
        m.sin_estado = True
        self.assertEqual(self.enviar(m).nivel, EstadoTrabajo.ACEPTADO_SPOOLER)

    def test_envio_parcial_cancela_el_trabajo_y_cierra(self):
        m = MundoWindows()
        m.escrito_parcial = True
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m)
        self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.ENVIO_FALLIDO, True))
        self.assertIn(("SetJob", 42, 5), m.eventos)                         # JOB_CONTROL_DELETE
        self.assertNotIn("EndPagePrinter", m.nombres())
        self.assertEqual(m.nombres()[-1], "ClosePrinter")

    def test_fallo_de_windows_al_escribir(self):
        m = MundoWindows()
        m.fallos["WritePrinter"] = ErrorWin(31, "WritePrinter", "Un dispositivo no funciona.")
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m)
        self.assertEqual(cm.exception.codigo, CodigoError.ENVIO_FALLIDO)
        self.assertIn("31", cm.exception.detalle)
        self.assertIn(("SetJob", 42, 5), m.eventos)
        self.assertEqual(m.nombres()[-1], "ClosePrinter")

    def test_error_inesperado_se_clasifica(self):
        m = MundoWindows()
        m.fallos["StartPagePrinter"] = RuntimeError("bug")
        with self.assertRaises(ErrorImpresion) as cm:
            self.enviar(m)
        self.assertEqual(cm.exception.codigo, CodigoError.ERROR_INTERNO)

    def test_rechaza_lo_que_no_son_bytes(self):
        m = MundoWindows()
        for carga in ("texto", carga_doc(Texto("x"))):
            with self.assertRaises(ErrorImpresion) as cm:
                self.enviar(m, carga)
            self.assertEqual(cm.exception.codigo, CodigoError.FORMATO_INCOMPATIBLE)
        self.assertEqual(m.eventos, [])


# ---------------------------------------------------------------- windows_driver / GDI (simulado)
class WindowsDriverTests(TestCase):
    def imprimir(self, m, *lineas, columnas=32, **kw):
        with m.parchear():
            return BackendWindowsDriver().enviar(impresora_win("windows_driver", **kw), carga_doc(*lineas, columnas=columnas),
                                                 "Comprobante N° 9")

    def test_dibuja_el_documento_con_el_controlador(self):
        m = MundoWindows()
        r = self.imprimir(m, Texto("Hola"), Par("Total", "$1.000"))
        self.assertEqual([t for _, _, t, *_ in m.dibujado], ["Hola", "Total" + "$1.000".rjust(27)])
        self.assertEqual([e[0] for e in m.eventos if e[0] in ("CreatePrinterDC", "StartDoc", "StartPage", "EndPage", "EndDoc", "DeleteDC")],
                         ["CreatePrinterDC", "StartDoc", "StartPage", "EndPage", "EndDoc", "DeleteDC"])
        self.assertIn(("StartDoc", "Comprobante N° 9"), m.eventos)
        self.assertIn(("CreatePrinterDC", "POS-58"), m.eventos)
        self.assertEqual(r.nivel, EstadoTrabajo.ACEPTADO_SPOOLER)
        self.assertNotEqual(r.nivel, EstadoTrabajo.CONFIRMADO)

    def test_respeta_el_orden_alineacion_y_lineas_en_blanco_del_documento(self):
        m = MundoWindows(alto=10000)
        doc = (Texto("Negocio", alinear="centro"), Separador("-"), Vacia(), Texto("fin", alinear="der"))
        self.imprimir(m, *doc)
        esperado = [t for t, _, _ in lineas_del_documento(Documento(doc), 32)]
        self.assertEqual([t for _, _, t, *_ in m.dibujado], [t for t in esperado if t.strip()])
        self.assertEqual(m.dibujado[0][2], "Negocio".center(32))
        self.assertEqual(m.dibujado[-1][2], "fin".rjust(32))
        ys = [y for _, y, *_ in m.dibujado]
        self.assertEqual(ys, sorted(ys))
        self.assertGreater(ys[-1] - ys[-2], ys[1] - ys[0])        # la línea en blanco dejó su espacio

    def test_la_fuente_se_ajusta_al_ancho_del_papel(self):
        m = MundoWindows(ancho=384)                                # ≈ 58 mm a 203 ppp
        self.imprimir(m, Texto("0" * 32))
        _, _, texto, nombre, alto, peso, _ = m.dibujado[0]
        self.assertEqual((nombre, peso), ("Courier New", 400))
        self.assertLessEqual(len(texto) * 0.6 * abs(alto), 384)
        self.assertLess(abs(alto), round(10 * 203 / 72))           # tuvo que achicarla respecto de 10 pt

    def test_en_papel_ancho_se_queda_en_el_tamano_base(self):
        m = MundoWindows(ancho=2400)
        self.imprimir(m, Texto("hola"))
        self.assertEqual(abs(m.dibujado[0][4]), round(10 * 203 / 72))

    def test_negrita_y_texto_doble(self):
        m = MundoWindows(alto=10000)
        self.imprimir(m, Texto("normal"), Texto("negrita", negrita=True), Texto("doble", grande=True),
                      Par("TOTAL", "$5", negrita=True, grande=True))
        base_px = abs(m.dibujado[0][4])
        pesos = [d[5] for d in m.dibujado]
        altos = [abs(d[4]) for d in m.dibujado]
        self.assertEqual(pesos, [400, 700, 400, 700])
        self.assertEqual(altos, [base_px, base_px, base_px * 2, base_px * 2])
        self.assertEqual(len(m.dibujado[3][2]), 16)                # el texto doble usa la mitad de columnas

    def test_pagina_nueva_cuando_no_cabe(self):
        m = MundoWindows(alto=120)
        self.imprimir(m, *[Texto(f"línea {i}") for i in range(12)])
        self.assertGreater(m.paginas, 1)
        self.assertEqual(m.nombres().count("StartPage"), m.nombres().count("EndPage"))
        self.assertEqual(m.nombres().count("EndDoc"), 1)
        self.assertEqual(len(m.dibujado), 12)
        for pagina in range(1, m.paginas + 1):
            ys = [d[1] for d in m.dibujado if d[6] == pagina]
            self.assertEqual(ys[0], 0)
            self.assertLessEqual(max(ys), 120)

    def test_fuente_propia(self):
        m = MundoWindows()
        self.imprimir(m, Texto("x"), fuente="Consolas")
        self.assertEqual(m.dibujado[0][3], "Consolas")

    def test_papel_demasiado_angosto(self):
        m = MundoWindows(ancho=30)
        with self.assertRaises(ErrorImpresion) as cm:
            self.imprimir(m, Texto("x"))
        self.assertEqual(cm.exception.codigo, CodigoError.ENVIO_FALLIDO)
        self.assertIn("demasiado angosto", cm.exception.mensaje)
        self.assertEqual(m.dibujado, [])
        self.assertEqual(m.nombres()[-1], "DeleteDC")

    def test_impresora_inexistente_no_llega_a_crear_el_contexto(self):
        m = MundoWindows()
        with self.assertRaises(ErrorImpresion) as cm:
            self.imprimir(m, Texto("x"), nombre="No existe")
        self.assertEqual(cm.exception.codigo, CodigoError.DESTINO_NO_ENCONTRADO)
        self.assertNotIn("CreatePrinterDC", m.nombres())

    def test_no_lista_segun_windows(self):
        m = MundoWindows({"POS-58": PAPEL_AGOTADO})
        with self.assertRaises(ErrorImpresion) as cm:
            self.imprimir(m, Texto("x"))
        self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.IMPRESORA_NO_LISTA, True))
        self.assertNotIn("CreatePrinterDC", m.nombres())

    def test_el_controlador_no_puede_abrir_la_impresora(self):
        m = MundoWindows()
        with mock.patch.object(DCFalso, "CreatePrinterDC", side_effect=ErrorGdi("CreateDC failed")):
            with self.assertRaises(ErrorImpresion) as cm:
                self.imprimir(m, Texto("x"))
        self.assertEqual((cm.exception.codigo, cm.exception.reintentable), (CodigoError.ENVIO_FALLIDO, True))
        self.assertIn("controlador", cm.exception.mensaje)
        self.assertNotIn("StartDoc", m.nombres())
        self.assertEqual(m.nombres()[-1], "DeleteDC")

    def test_fallo_a_mitad_aborta_el_documento_y_libera_el_contexto(self):
        m = MundoWindows()
        m.fallos_dc["TextOut"] = ErrorGdi("impresora sin respuesta")
        with self.assertRaises(ErrorImpresion) as cm:
            self.imprimir(m, Texto("uno"), Texto("dos"))
        self.assertEqual(cm.exception.codigo, CodigoError.ENVIO_FALLIDO)
        self.assertEqual(m.nombres()[-2:], ["AbortDoc", "DeleteDC"])
        self.assertNotIn("EndDoc", m.nombres())

    def test_error_de_windows_en_gdi_se_clasifica(self):
        m = MundoWindows()
        m.fallos_dc["TextOut"] = ErrorWin(5, "TextOut", "Acceso denegado")
        with self.assertRaises(ErrorImpresion) as cm:
            self.imprimir(m, Texto("x"))
        self.assertEqual(cm.exception.codigo, CodigoError.SIN_PERMISOS)

    def test_rechaza_lo_que_no_es_un_documento(self):
        m = MundoWindows()
        for carga in (b"bytes", "texto"):
            with m.parchear(), self.assertRaises(ErrorImpresion) as cm:
                BackendWindowsDriver().enviar(impresora_win("windows_driver"), carga)
            self.assertEqual(cm.exception.codigo, CodigoError.FORMATO_INCOMPATIBLE)
        self.assertEqual(m.eventos, [])


# ---------------------------------------------------------------- estado y prueba de conexión (simulado)
class EstadoYDiagnosticoTests(TestCase):
    def test_estado_solo_afirma_lo_que_windows_informa(self):
        with MundoWindows({"POS-58": 0}).parchear():
            e = BackendWindowsRaw().consultar_estado(impresora_win("windows_raw"))
        self.assertEqual((e.en_linea, e.sin_papel, e.tapa_abierta), (None, None, None))   # sin avisos ≠ «lista»

    def test_estado_con_avisos(self):
        with MundoWindows({"POS-58": DESCONECTADA | PAPEL_AGOTADO | TAPA_ABIERTA}).parchear():
            e = BackendWindowsRaw().consultar_estado(impresora_win("windows_raw"))
        self.assertEqual((e.en_linea, e.sin_papel, e.tapa_abierta), (False, True, True))
        self.assertIn("0x00400090", e.detalle)

    def test_estado_ilegible(self):
        m = MundoWindows()
        m.sin_estado = True
        with m.parchear():
            e = BackendWindowsRaw().consultar_estado(impresora_win("windows_raw"))
        self.assertEqual((e.en_linea, e.sin_papel), (None, None))

    def test_probar_conexion_no_promete_mas_de_lo_que_sabe(self):
        with MundoWindows().parchear():
            d = BackendWindowsDriver().probar_conexion(impresora_win("windows_driver"))
        self.assertTrue(d.ok)
        self.assertIn("No se puede confirmar", d.mensaje)

    def test_probar_conexion_con_problemas_o_inexistente(self):
        with MundoWindows({"POS-58": DESCONECTADA}).parchear():
            d = BackendWindowsRaw().probar_conexion(impresora_win("windows_raw"))
        self.assertFalse(d.ok)
        self.assertIn("desconectada", d.mensaje)
        with MundoWindows().parchear():
            d = BackendWindowsRaw().probar_conexion(impresora_win("windows_raw", "No existe"))
        self.assertFalse(d.ok)
        self.assertIn("no está instalada", d.mensaje)

    def test_probar_conexion_sin_windows(self):
        with mock.patch.dict(sys.modules, {"pywintypes": None, "win32print": None}):
            d = BackendWindowsRaw().probar_conexion(impresora_win("windows_raw"))
        self.assertFalse(d.ok)


# ---------------------------------------------------------------- con el servicio central (simulado)
class ConElServicioCentralTests(TestCase):
    def setUp(self):
        self.m = MundoWindows()
        p = mock.patch.object(windows, "_win32", side_effect=lambda gdi=False: self.m.ns)
        p.start()
        self.addCleanup(p.stop)
        self.raw = Impresora.objects.create(nombre="Térmica", backend="windows_raw", protocolo="escpos", columnas=32,
                                            parametros={"impresora": "POS-58"}, predeterminada=True)
        self.drv = Impresora.objects.create(nombre="Controlador", backend="windows_driver", protocolo="documento",
                                            columnas=32, parametros={"impresora": "Oficina"})
        self.venta = hacer_venta(descuento=500)

    def test_regresion_escpos_los_bytes_son_los_del_renderizador(self):
        t = servicio.imprimir_comprobante(self.venta, self.raw)
        esperado = RenderizadorEscPos().render(documento_comprobante(self.venta, Config.actual()), self.raw.perfil())
        self.assertEqual(self.m.escritos, [esperado])
        self.assertTrue(esperado.startswith(b"\x1b@\x1bt\x13") and esperado.endswith(b"\x1bd\x06\x1dV\x00"))
        self.assertEqual((t.estado, t.referencia, t.backend), ("aceptado_spooler", "42", "windows_raw"))

    def test_aceptado_no_se_presenta_como_impreso(self):
        for imp in (self.raw, self.drv):
            t = servicio.imprimir_comprobante(self.venta, imp)
            self.assertEqual(t.estado, "aceptado_spooler")
            self.assertIn("no confirma", t.mensaje)
            self.assertNotEqual(t.estado, "confirmado")

    def test_el_controlador_recibe_el_documento_completo_del_comprobante(self):
        t = servicio.imprimir_comprobante(self.venta, self.drv)
        self.assertEqual(t.estado, "aceptado_spooler")
        textos = [d[2] for d in self.m.dibujado]
        esperado = [x for x, _, _ in lineas_del_documento(documento_comprobante(self.venta, Config.actual()), 32) if x.strip()]
        self.assertEqual(textos, esperado)
        self.assertTrue(any("TOTAL PAGADO" in x and "$11.900" in x for x in textos))
        self.assertTrue(any(d[5] == 400 for d in self.m.dibujado))

    def test_ambos_caminos_conviven_sin_tocar_la_venta(self):
        antes = (Venta.objects.values().get(pk=self.venta.pk), list(DetalleVenta.objects.values()))
        a = servicio.imprimir_comprobante(self.venta, self.raw)
        b = servicio.imprimir_comprobante(self.venta, self.drv)
        self.assertEqual((a.estado, b.estado), ("aceptado_spooler", "aceptado_spooler"))
        self.assertEqual((len(self.m.escritos), len(self.m.dibujado) > 0), (1, True))
        self.assertEqual((Venta.objects.values().get(pk=self.venta.pk), list(DetalleVenta.objects.values())), antes)
        self.assertEqual(Venta.objects.count(), 1)

    def test_no_se_duplica_al_reintentar(self):
        a = servicio.imprimir_comprobante(self.venta, self.raw, clave="k1")
        b = servicio.imprimir_comprobante(self.venta, self.raw, clave="k1")
        c = servicio.imprimir_comprobante(self.venta, self.raw)
        self.assertEqual((a.pk, b.pk, c.pk), (a.pk, a.pk, a.pk))
        self.assertEqual(len(self.m.escritos), 1)

    def test_protocolo_y_backend_incompatibles(self):
        Impresora.objects.filter(pk=self.drv.pk).update(protocolo="escpos")
        Impresora.objects.filter(pk=self.raw.pk).update(protocolo="documento")
        for imp in (self.raw, self.drv):
            t = servicio.imprimir_comprobante(self.venta, Impresora.objects.get(pk=imp.pk))
            self.assertEqual(t.codigo_error, "formato_incompatible")
        self.assertEqual(self.m.eventos, [])

    def test_impresora_desconectada_deja_error_y_la_venta_intacta(self):
        self.m.impresoras["POS-58"] = DESCONECTADA
        antes = Venta.objects.values().get(pk=self.venta.pk)
        t = servicio.imprimir_comprobante(self.venta, self.raw)
        self.assertEqual((t.estado, t.codigo_error, t.reintentable), ("error", "impresora_no_lista", True))
        self.assertIn("desconectada", t.mensaje)
        self.assertEqual(Venta.objects.values().get(pk=self.venta.pk), antes)
        self.m.impresoras["POS-58"] = 0                        # la reconectan: se puede reintentar
        t2 = servicio.imprimir_comprobante(self.venta, self.raw)
        self.assertEqual((t2.estado, t2.pk != t.pk), ("aceptado_spooler", True))

    def test_impresora_inexistente_y_sin_permisos_llegan_clasificadas(self):
        Impresora.objects.filter(pk=self.raw.pk).update(parametros={"impresora": "Borrada"})
        t = servicio.imprimir_comprobante(self.venta, Impresora.objects.get(pk=self.raw.pk))
        self.assertEqual(t.codigo_error, "destino_no_encontrado")
        self.m.fallos["OpenPrinter"] = ErrorWin(5, "OpenPrinter", "Acceso denegado")
        t = servicio.imprimir_comprobante(self.venta, self.drv)
        self.assertEqual(t.codigo_error, "sin_permisos")

    def test_configuracion_incompleta(self):
        Impresora.objects.filter(pk=self.raw.pk).update(parametros={})
        t = servicio.imprimir_comprobante(self.venta, Impresora.objects.get(pk=self.raw.pk))
        self.assertEqual((t.codigo_error, "falta elegir" in t.detalle), ("no_configurada", True))
        self.assertEqual(self.m.eventos, [])

    def test_si_el_controlador_falla_a_mitad_queda_error_y_no_aceptado(self):
        self.m.fallos_dc["TextOut"] = ErrorGdi("sin respuesta")
        t = servicio.imprimir_comprobante(self.venta, self.drv)
        self.assertEqual((t.estado, t.codigo_error), ("error", "envio_fallido"))
        self.assertIn("AbortDoc", self.m.nombres())


# ---------------------------------------------------------------- REAL: solo en Windows con pywin32; no imprime nada
def _hay_pywin32():
    try:
        import pywintypes, win32print  # noqa: F401
        return sys.platform == "win32"
    except ImportError:
        return False


@skipUnless(_hay_pywin32(), "Solo en Windows con pywin32 instalado (prueba real de solo lectura).")
class WindowsRealSoloLecturaTests(TestCase):
    """Consulta de verdad el spooler de este equipo. No imprime y no cambia nada."""

    def test_lista_las_impresoras_instaladas(self):
        destinos = BackendWindowsRaw().listar_destinos()
        for d in destinos:
            self.assertTrue(isinstance(d.id, str) and d.id)
        print("\n  [real] impresoras que ve Windows:", [d.nombre for d in destinos] or "(ninguna)")

    def test_una_impresora_inexistente_se_informa_sin_imprimir(self):
        for backend in (BackendWindowsRaw(), BackendWindowsDriver()):
            d = backend.probar_conexion(impresora_win(backend.clave, "Impresora que no existe 9f3a"))
            self.assertFalse(d.ok)
            print("\n  [real]", backend.clave, "→", d.mensaje, d.detalles)

    def test_estado_de_cada_impresora_instalada(self):
        for destino in BackendWindowsRaw().listar_destinos():
            d = BackendWindowsRaw().probar_conexion(impresora_win("windows_raw", destino.id))
            print("\n  [real]", destino.id, "→", d.ok, d.mensaje)
