"""Etapa 9.1: núcleo de impresión. Todo con implementaciones falsas: NO hay hardware ni Windows en estas pruebas.
Que pasen en Linux no demuestra que funcione en Windows ni con una impresora real (eso se prueba en etapas posteriores)."""
import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .boleta import texto_boleta
from .impresoras import base, renderizadores, servicio
from .impresoras.documento import Documento, Par, Separador, Texto, Vacia, documento_comprobante
from .impresoras.renderizadores import (CargaDocumento, ESC, GS, PerfilImpresion, RenderizadorDocumento, RenderizadorEscPos,
                                        RenderizadorTexto, codificar, lineas_del_documento)
from .impresoras.resultados import (CodigoError, Diagnostico, ErrorImpresion, EstadoImpresora, EstadoTrabajo,
                                    ResultadoEnvio, clasificar_excepcion)
from .models import Config, DetalleVenta, Impresora, TrabajoImpresion, Venta


# ---------------------------------------------------------------- ayudas
def hacer_venta(detalles=None, **campos):
    datos = dict(neto=10000, iva=1900, total=11900, metodo_pago="efectivo", impuesto_nombre="IVA", impuesto_pct=19,
                 impuesto_incluido=True)
    datos.update(campos)
    v = Venta.objects.create(**datos)
    for d in detalles or [dict(nombre="Arroz chaufa", precio=4500, cantidad=2), dict(nombre="Té", precio=1000, cantidad=1)]:
        DetalleVenta.objects.create(venta=v, **d)
    return v


def desarmar_escpos(datos, codificacion):
    """Quita los comandos ESC/POS que genera el renderizador y devuelve (líneas de texto, comandos encontrados)."""
    texto, comandos, i = bytearray(), [], 0
    while i < len(datos):
        c, n = datos[i:i + 1], datos[i + 1:i + 2]
        if c == ESC and n == b"@":
            comandos.append(("init",)); i += 2
        elif c == ESC and n in (b"t", b"E", b"d"):
            comandos.append((n.decode(), datos[i + 2])); i += 3
        elif c == GS and n in (b"!", b"V"):
            comandos.append((n.decode(), datos[i + 2])); i += 3
        else:
            texto += c; i += 1
    return texto.decode(codificacion).split("\n")[:-1], comandos


class BackendFalso(base.Backend):
    """Un transporte que no imprime: guarda lo que recibe. Sirve para probar el servicio sin hardware."""
    clave = "falso"
    nombre = "Falso"

    def __init__(self, formatos=("bytes",), nivel=EstadoTrabajo.ENVIADO, niveles=(EstadoTrabajo.ENVIADO,), error=None,
                 problemas=(), referencia=""):
        self.formatos, self.nivel, self.niveles, self.error = formatos, nivel, niveles, error
        self.problemas, self.referencia = list(problemas), referencia
        self.recibido = []

    def validar_parametros(self, parametros):
        return self.problemas

    def enviar(self, impresora, carga, nombre_trabajo=""):
        self.recibido.append((carga, nombre_trabajo))
        if self.error:
            raise self.error
        return ResultadoEnvio(self.nivel, referencia=self.referencia)


class ConImpresoraFalsa:
    """Registra un backend falso y crea una Impresora que lo usa (se limpia sola al terminar la prueba)."""

    def preparar(self, protocolo="escpos", **kw):
        self.backend = BackendFalso(**kw)
        base.registrar_backend(self.backend, reemplazar=True)
        self.addCleanup(base.desregistrar_backend, "falso")
        self.impresora = Impresora.objects.create(nombre="Falsa", backend="falso", protocolo=protocolo,
                                                  columnas=32, predeterminada=True)
        return self.backend


# ---------------------------------------------------------------- 1 y 2: el documento conserva el comprobante
class DocumentoConservaElComprobanteTests(TestCase):
    """El renderizador de texto sobre el Documento da EXACTAMENTE lo mismo que texto_boleta (el comprobante actual)."""

    def igual(self, venta):
        for papel, cols in (("58", 32), ("80", 48)):
            c = Config.actual()
            c.papel = papel
            c.save()
            esperado = texto_boleta(venta, c)
            doc = documento_comprobante(venta, c)
            obtenido = RenderizadorTexto().render(doc, PerfilImpresion(columnas=cols))
            self.assertEqual(obtenido, esperado, f"papel {papel} mm")

    def completo(self):
        c = Config.actual()
        c.nombre_negocio, c.nombre_jefe, c.rut = "Restaurante Chino Hua Xia Gran Banquete Familiar", "Sra. Li", "76.123.456-7"
        c.direccion, c.telefono, c.contacto = "Av. Siempre Viva 742, local 3, Santiago", "+56 9 1234 5678", "hola@huaxia.example"
        c.mensaje_final = "Gracias por su visita, vuelva pronto a disfrutar"
        c.save()

    def test_venta_simple_con_impuesto(self):
        self.completo()
        self.igual(hacer_venta(nota="Mesa 3"))

    def test_nombres_largos_y_menu_con_contenido(self):
        self.completo()
        v = hacer_venta(detalles=[
            dict(nombre="Combo familiar con arroz chaufa, tallarines salteados y pollo agridulce", precio=18900, cantidad=2,
                 contenido=[{"nombre": "Arroz chaufa especial con camarones y cerdo", "cantidad": 1},
                            {"nombre": "Bebida", "cantidad": 2}]),
            dict(nombre="Té", precio=1000, cantidad=1)], neto=31681, iva=6019, total=37800)
        self.igual(v)

    def test_descuento_cajero_y_nota(self):
        ana = User.objects.create_user("ana", first_name="Ana")
        self.igual(hacer_venta(descuento=1000, cajero=ana, nota="Para llevar"))

    def test_impuesto_sumado_al_precio(self):
        self.igual(hacer_venta(neto=10000, iva=1800, total=11800, impuesto_nombre="IGV", impuesto_pct=18,
                               impuesto_incluido=False))

    def test_sin_impuesto_ni_metodo_de_pago_ni_mensaje_final(self):
        c = Config.actual()
        c.mensaje_final = ""
        c.save()
        self.igual(hacer_venta(neto=11900, iva=0, total=11900, metodo_pago="", impuesto_nombre="", impuesto_pct=0))

    def test_venta_anulada(self):
        u = User.objects.create_user("jefe")
        self.igual(hacer_venta(anulada_en=timezone.now(), anulada_por=u, motivo_anulacion="Cobro equivocado"))

    def test_otra_moneda_y_formato(self):
        c = Config.actual()
        c.moneda_simbolo, c.moneda_antes, c.separador_miles = "S/", False, ","
        c.save()
        self.igual(hacer_venta())

    def test_los_importes_e_impuestos_son_los_de_la_venta_no_los_de_hoy(self):
        """Reimprimir una venta antigua muestra el impuesto con que se cobró aunque hoy la configuración sea otra."""
        v = hacer_venta()                                    # IVA 19 % incluido
        c = Config.actual()
        c.impuesto_nombre, c.iva_pct, c.impuesto_incluido = "IGV", 18, False
        c.save()
        texto = RenderizadorTexto().render(documento_comprobante(v, c), PerfilImpresion(columnas=48))
        self.assertIn("IVA 19% incluido", texto)
        self.assertNotIn("IGV", texto)
        for montos in ("$10.000", "$1.900", "$11.900"):
            self.assertIn(montos, texto)

    def test_el_documento_se_serializa_y_se_reconstruye(self):
        doc = documento_comprobante(hacer_venta(descuento=500, nota="Mesa 1"), Config.actual())
        datos = json.loads(json.dumps(doc.a_dict()))
        self.assertEqual(Documento.desde_dict(datos), doc)

    def test_el_documento_no_depende_del_ancho(self):
        doc = documento_comprobante(hacer_venta(), Config.actual())
        for l in doc.lineas:
            self.assertIsInstance(l, (Texto, Par, Separador, Vacia))
        self.assertNotEqual(lineas_del_documento(doc, 32), lineas_del_documento(doc, 48))


# ---------------------------------------------------------------- 3 y 4: renderizadores, ancho y codificaciones
class RenderizadoresTests(TestCase):
    def test_escpos_y_texto_dan_las_mismas_lineas(self):
        v = hacer_venta(detalles=[dict(nombre="Ñoquis de pingüino con café ¿y más?", precio=4500, cantidad=2)],
                        nota="Señora Ángela")
        doc = documento_comprobante(v, Config.actual())
        for cols in (32, 42, 48):
            perfil = PerfilImpresion(columnas=cols)
            texto = RenderizadorTexto().render(doc, perfil).split("\n")
            lineas, _ = desarmar_escpos(RenderizadorEscPos().render(doc, perfil), perfil.codificacion)
            self.assertEqual(lineas, texto, f"{cols} columnas")

    def test_ninguna_linea_pasa_del_ancho(self):
        v = hacer_venta(detalles=[dict(nombre="Combo " + "muy largo " * 10, precio=1000, cantidad=1,
                                       contenido=[{"nombre": "Contenido " * 8, "cantidad": 1}])])
        for cols in (24, 32, 42, 48):
            for linea in RenderizadorTexto().render(documento_comprobante(v, Config.actual()),
                                                    PerfilImpresion(columnas=cols)).split("\n"):
                self.assertLessEqual(len(linea), cols, linea)

    def test_secuencia_escpos(self):
        doc = Documento((Texto("Hola"),))
        _, cmd = desarmar_escpos(RenderizadorEscPos().render(doc, PerfilImpresion(columnas=32)), "cp858")
        self.assertEqual(cmd, [("init",), ("t", 19), ("d", 6), ("V", 0)])      # inicio, página 858, avance, corte

    def test_sin_corte_y_con_pagina_propia(self):
        doc = Documento((Texto("Hola"),))
        perfil = PerfilImpresion(columnas=32, cortar=False, escpos_pagina=7, avance_final=0)
        _, cmd = desarmar_escpos(RenderizadorEscPos().render(doc, perfil), "cp858")
        self.assertEqual(cmd, [("init",), ("t", 7)])

    def test_paginas_de_codigos_habituales(self):
        for codec, numero in (("cp437", 0), ("cp850", 2), ("cp858", 19), ("cp1252", 16)):
            self.assertEqual(PerfilImpresion(codificacion=codec).pagina, numero)

    def test_negrita_y_texto_grande(self):
        doc = Documento((Texto("Normal"), Texto("TOTAL", negrita=True), Texto("GRANDE ", grande=True, alinear="centro"),
                         Texto("fin")))
        datos = RenderizadorEscPos().render(doc, PerfilImpresion(columnas=32, escpos_pagina=None, codificacion="cp858"))
        _, cmd = desarmar_escpos(datos, "cp858")
        self.assertIn(("E", 1), cmd)
        self.assertIn(("!", 0x11), cmd)
        self.assertEqual(cmd.count(("E", 0)), 1)                  # se apaga una sola vez
        self.assertEqual(cmd.count(("!", 0)), 1)
        self.assertEqual([t for t, _, _ in lineas_del_documento(doc, 32)][2], "GRANDE".center(16))   # mitad de columnas

    def test_las_cuatro_codificaciones_conservan_tildes_y_enie(self):
        texto = "ñÑ áéíóú ü ¿¡"
        for codec in renderizadores.CODIFICACIONES:
            b = codificar(texto, codec)
            self.assertEqual(len(b), len(texto), codec)           # un byte por carácter: no se rompe el ancho
            self.assertEqual(b.decode(codec), texto)

    def test_mayusculas_acentuadas_y_euro_solo_donde_existen(self):
        self.assertEqual(codificar("ÁÉÍÓÚ", "cp858").decode("cp858"), "ÁÉÍÓÚ")
        self.assertEqual(codificar("€", "cp858").decode("cp858"), "€")
        self.assertEqual(codificar("€", "cp437"), b"?")          # no existe en esa página: se avisa con «?», no se rompe

    def test_lo_que_no_existe_se_aproxima_o_se_cambia_por_interrogacion(self):
        self.assertEqual(codificar("ń", "cp858"), b"n")
        self.assertEqual(codificar("漢", "cp858"), b"?")
        self.assertEqual(codificar("😀", "cp437"), b"?")

    def test_los_caracteres_de_control_no_pueden_inyectar_comandos(self):
        malo = "Té\x1b@\x1dV\x00\x07"
        b = codificar(malo, "cp858")
        self.assertNotIn(b"\x1b", b)
        self.assertNotIn(b"\x1d", b)
        self.assertNotIn(b"\x00", b)

    def test_codificacion_invalida_es_un_error_clasificado(self):
        with self.assertRaises(ErrorImpresion) as cm:
            RenderizadorEscPos().render(Documento((Texto("x"),)), PerfilImpresion(codificacion="utf-8"))
        self.assertEqual(cm.exception.codigo, CodigoError.NO_CONFIGURADA)

    def test_protocolo_desconocido(self):
        with self.assertRaises(ErrorImpresion) as cm:
            renderizadores.obtener_renderizador("zpl")
        self.assertEqual(cm.exception.codigo, CodigoError.PROTOCOLO_NO_SOPORTADO)

    def test_se_puede_registrar_otro_protocolo_sin_tocar_nada_mas(self):
        class Otro(renderizadores.Renderizador):
            protocolo, formato = "otro", "bytes"

            def render(self, documento, perfil):
                return b"otro"
        self.addCleanup(renderizadores._RENDERIZADORES.pop, "otro", None)
        renderizadores.registrar_renderizador(Otro())
        self.assertEqual(renderizadores.obtener_renderizador("otro").render(None, None), b"otro")
        with self.assertRaises(ValueError):
            renderizadores.registrar_renderizador(Otro())


# ---------------------------------------------------------------- 5 y 6: backends falsos, estados y errores
class ServicioConBackendsFalsosTests(ConImpresoraFalsa, TestCase):
    def test_envia_bytes_escpos_y_queda_registrado(self):
        b = self.preparar()
        u = User.objects.create_user("caja")
        v = hacer_venta()
        t = servicio.imprimir_comprobante(v, usuario=u)
        self.assertEqual(len(b.recibido), 1)
        carga, nombre = b.recibido[0]
        self.assertIsInstance(carga, bytes)
        self.assertEqual(nombre, f"Comprobante N° {v.pk}")
        lineas, _ = desarmar_escpos(carga, "cp858")
        self.assertIn(f"COMPROBANTE DE VENTA N° {v.pk}".center(32), lineas)
        t.refresh_from_db()
        self.assertEqual((t.venta, t.impresora, t.usuario, t.estado, t.reimpresion, t.backend, t.impresora_nombre),
                         (v, self.impresora, u, "enviado", False, "falso", "Falsa"))
        self.assertIsNotNone(t.finalizado)

    def test_un_backend_de_texto_recibe_texto(self):
        b = self.preparar(protocolo="texto", formatos=("texto",))
        v = hacer_venta()
        t = servicio.imprimir_comprobante(v)
        self.assertEqual(t.estado, "enviado")
        self.assertEqual(b.recibido[0][0], RenderizadorTexto().render(documento_comprobante(v, Config.actual()),
                                                                      PerfilImpresion(columnas=32)))

    def test_enviado_no_se_presenta_como_impreso(self):
        self.preparar()
        t = servicio.imprimir_comprobante(hacer_venta())
        self.assertEqual(t.estado, "enviado")
        self.assertIn("No hay confirmación", t.mensaje)
        for estado in EstadoTrabajo:
            self.assertNotIn("se imprimió", estado.mensaje_usuario.lower())
        self.assertNotIn("impresión confirmada", t.mensaje.lower())

    def test_aceptado_por_el_spooler_es_otro_nivel(self):
        self.preparar(nivel=EstadoTrabajo.ACEPTADO_SPOOLER, niveles=(EstadoTrabajo.ENVIADO, EstadoTrabajo.ACEPTADO_SPOOLER),
                      referencia="cola-17")
        t = servicio.imprimir_comprobante(hacer_venta())
        self.assertEqual((t.estado, t.referencia), ("aceptado_spooler", "cola-17"))
        self.assertIn("no confirma", t.mensaje)

    def test_un_backend_no_puede_afirmar_mas_de_lo_que_declara(self):
        self.preparar(nivel=EstadoTrabajo.CONFIRMADO)            # solo declara poder «enviar»
        t = servicio.imprimir_comprobante(hacer_venta())
        self.assertEqual((t.estado, t.codigo_error), ("error", "resultado_invalido"))

    def test_si_lo_declara_puede_confirmar(self):
        self.preparar(nivel=EstadoTrabajo.CONFIRMADO, niveles=(EstadoTrabajo.ENVIADO, EstadoTrabajo.CONFIRMADO))
        self.assertEqual(servicio.imprimir_comprobante(hacer_venta()).estado, "confirmado")

    def test_un_resultado_que_no_es_resultado_es_error(self):
        b = self.preparar()
        b.enviar = lambda *a, **k: "listo"
        self.assertEqual(servicio.imprimir_comprobante(hacer_venta()).codigo_error, "resultado_invalido")

    def test_sin_impresora_configurada(self):
        self.impresora = None
        v = hacer_venta()
        t = servicio.imprimir_comprobante(v)
        self.assertEqual((t.estado, t.codigo_error, t.impresora), ("error", "no_configurada", None))
        self.assertEqual(t.venta, v)

    def test_impresora_desactivada(self):
        self.preparar()
        Impresora.objects.update(activa=False)
        self.assertEqual(servicio.imprimir_comprobante(hacer_venta()).codigo_error, "impresora_inactiva")
        self.assertEqual(self.backend.recibido, [])

    def test_backend_que_no_existe_en_esta_instalacion(self):
        Impresora.objects.create(nombre="USB", backend="usb", predeterminada=True, parametros={"vid": "0x1", "pid": "0x2"})
        t = servicio.imprimir_comprobante(hacer_venta())
        self.assertEqual((t.estado, t.codigo_error), ("error", "backend_no_disponible"))

    def test_protocolo_desconocido_y_formato_incompatible(self):
        b = self.preparar(protocolo="zpl")
        self.assertEqual(servicio.imprimir_comprobante(hacer_venta()).codigo_error, "protocolo_no_soportado")
        Impresora.objects.update(protocolo="escpos")
        b.formatos = ("texto",)
        self.assertEqual(servicio.imprimir_comprobante(hacer_venta(), reimpresion=True).codigo_error, "formato_incompatible")
        self.assertEqual(b.recibido, [])

    def test_parametros_invalidos(self):
        b = self.preparar(problemas=["falta el puerto"])
        t = servicio.imprimir_comprobante(hacer_venta())
        self.assertEqual((t.codigo_error, t.detalle), ("no_configurada", "falta el puerto"))
        self.assertEqual(b.recibido, [])

    def test_clasificacion_de_excepciones(self):
        casos = [(TimeoutError("t"), "tiempo_agotado", True), (ConnectionRefusedError("c"), "conexion_rechazada", True),
                 (PermissionError("p"), "sin_permisos", False), (FileNotFoundError("f"), "destino_no_encontrado", True),
                 (OSError("o"), "envio_fallido", True), (ValueError("v"), "error_interno", False)]
        for exc, codigo, reintentable in casos:
            e = clasificar_excepcion(exc)
            self.assertEqual((e.codigo.value, e.reintentable), (codigo, reintentable), exc)
            self.assertIn(type(exc).__name__, e.detalle)
        propio = ErrorImpresion(CodigoError.SIN_PERMISOS, "x")
        self.assertIs(clasificar_excepcion(propio), propio)

    def test_el_error_de_un_backend_queda_clasificado_y_no_se_lanza(self):
        for exc, codigo in ((TimeoutError("no responde"), "tiempo_agotado"), (RuntimeError("bug"), "error_interno"),
                            (ErrorImpresion(CodigoError.DESTINO_NO_ENCONTRADO, "No está", "COM9"), "destino_no_encontrado")):
            b = self.preparar(error=exc)
            t = servicio.imprimir_comprobante(hacer_venta())
            self.assertEqual((t.estado, t.codigo_error), ("error", codigo))
            self.assertTrue(t.mensaje)
            self.assertIsNotNone(t.finalizado)
            TrabajoImpresion.objects.all().delete()
            Impresora.objects.all().delete()

    def test_interfaz_por_defecto_no_inventa_estados(self):
        b = base.Backend()
        self.assertIsNone(b.probar_conexion(None).ok)
        self.assertEqual(b.consultar_estado(None), EstadoImpresora())
        self.assertEqual((b.listar_destinos(), b.validar_parametros({})), ([], []))
        with self.assertRaises(NotImplementedError):
            b.enviar(None, b"")

    def test_registro_de_backends(self):
        class Otro(base.Backend):
            clave = "otro_x"
        self.addCleanup(base.desregistrar_backend, "otro_x")
        base.registrar_backend(Otro())
        self.assertIn("otro_x", base.backends_registrados())
        with self.assertRaises(ValueError):
            base.registrar_backend(Otro())
        base.registrar_backend(Otro(), reemplazar=True)
        with self.assertRaises(ValueError):
            base.registrar_backend(base.Backend())             # sin clave
        base.desregistrar_backend("otro_x")
        with self.assertRaises(ErrorImpresion):
            base.obtener_backend("otro_x")


# ---------------------------------------------------------------- 8: sin duplicados; la venta no se toca
class SinDuplicadosTests(ConImpresoraFalsa, TestCase):
    def setUp(self):
        self.venta = hacer_venta()

    def enviadas(self):
        return len(self.backend.recibido)

    def test_la_misma_clave_devuelve_el_mismo_trabajo(self):
        self.preparar()
        a = servicio.imprimir_comprobante(self.venta, clave="pantalla-1")
        b = servicio.imprimir_comprobante(self.venta, clave="pantalla-1")
        self.assertEqual(a.pk, b.pk)
        self.assertEqual((self.enviadas(), TrabajoImpresion.objects.count()), (1, 1))

    def test_la_misma_clave_tras_un_error_tampoco_reenvia(self):
        self.preparar(error=TimeoutError("x"))
        a = servicio.imprimir_comprobante(self.venta, clave="k")
        b = servicio.imprimir_comprobante(self.venta, clave="k")
        self.assertEqual((a.pk, a.estado, self.enviadas()), (b.pk, "error", 1))

    def test_primera_impresion_repetida_sin_clave_no_duplica(self):
        self.preparar()
        a = servicio.imprimir_comprobante(self.venta)
        b = servicio.imprimir_comprobante(self.venta)
        self.assertEqual(a.pk, b.pk)
        self.assertEqual((self.enviadas(), TrabajoImpresion.objects.count()), (1, 1))

    def test_despues_de_un_error_se_puede_reintentar(self):
        b = self.preparar(error=TimeoutError("x"))
        a = servicio.imprimir_comprobante(self.venta)
        b.error = None
        c = servicio.imprimir_comprobante(self.venta)
        self.assertNotEqual(a.pk, c.pk)
        self.assertEqual((a.estado, c.estado, self.enviadas()), ("error", "enviado", 2))

    def test_reimprimir_es_explicito_y_queda_marcado(self):
        self.preparar()
        servicio.imprimir_comprobante(self.venta)
        r = servicio.imprimir_comprobante(self.venta, reimpresion=True)
        r2 = servicio.imprimir_comprobante(self.venta, reimpresion=True)       # otra copia pedida a propósito
        self.assertTrue(r.reimpresion and r2.reimpresion)
        self.assertEqual((TrabajoImpresion.objects.count(), self.enviadas()), (3, 3))
        self.assertEqual(TrabajoImpresion.objects.filter(reimpresion=True).count(), 2)

    def test_doble_clic_en_reimprimir_con_un_trabajo_en_curso(self):
        self.preparar()
        en_curso = TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora, reimpresion=True)
        r = servicio.imprimir_comprobante(self.venta, reimpresion=True)
        self.assertEqual((r.pk, self.enviadas()), (en_curso.pk, 0))

    def test_un_trabajo_en_curso_demasiado_viejo_se_da_por_interrumpido(self):
        self.preparar()
        viejo = TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora)
        TrabajoImpresion.objects.filter(pk=viejo.pk).update(creado=timezone.now() - timedelta(minutes=5))
        nuevo = servicio.imprimir_comprobante(self.venta)
        viejo.refresh_from_db()
        self.assertEqual((viejo.estado, viejo.codigo_error), ("error", "interrumpido"))
        self.assertIn("no se sabe si salió", viejo.mensaje)
        self.assertEqual((nuevo.estado, self.enviadas()), ("enviado", 1))

    def test_un_trabajo_en_curso_reciente_no_se_duplica(self):
        self.preparar()
        en_curso = TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora)
        self.assertEqual(servicio.imprimir_comprobante(self.venta).pk, en_curso.pk)
        self.assertEqual(self.enviadas(), 0)

    def test_carrera_entre_dos_peticiones_gana_una_sola(self):
        """Otra petición crea el trabajo justo entre la comprobación y la creación: la base de datos lo impide."""
        self.preparar()
        original = TrabajoImpresion.objects.create
        atomic_real, hecho = transaction.atomic, []

        def atomic_con_competidor(*args, **kw):
            if not hecho:                          # el competidor se cuela justo antes de que empiece la creación
                hecho.append(1)
                original(venta=self.venta, impresora=self.impresora)
            return atomic_real(*args, **kw)
        with mock.patch.object(servicio.transaction, "atomic", side_effect=atomic_con_competidor):
            t = servicio.imprimir_comprobante(self.venta)
        self.assertEqual((TrabajoImpresion.objects.count(), self.enviadas()), (1, 0))
        self.assertEqual(t.pk, TrabajoImpresion.objects.get().pk)

    def test_la_base_de_datos_impide_dos_primeras_impresiones(self):
        self.preparar()
        TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora)
        TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora, reimpresion=True)   # reimpresión: permitida
        TrabajoImpresion.objects.create(venta=self.venta, impresora=self.impresora, estado="error")     # fallida: permitida

    def test_el_fallo_de_impresion_no_toca_la_venta(self):
        self.preparar(error=OSError("sin papel"))
        antes = Venta.objects.values().get(pk=self.venta.pk)
        detalles = list(DetalleVenta.objects.values())
        t = servicio.imprimir_comprobante(self.venta)
        self.assertEqual(t.estado, "error")
        self.assertEqual(Venta.objects.values().get(pk=self.venta.pk), antes)
        self.assertEqual(list(DetalleVenta.objects.values()), detalles)

    def test_reimprimir_nunca_crea_ventas(self):
        self.preparar()
        servicio.imprimir_comprobante(self.venta)
        for _ in range(3):
            servicio.imprimir_comprobante(self.venta, reimpresion=True)
        self.assertEqual((Venta.objects.count(), DetalleVenta.objects.count()), (1, 2))

    def test_una_reimpresion_conserva_los_importes_de_la_venta(self):
        self.preparar()
        servicio.imprimir_comprobante(self.venta)
        c = Config.actual()
        c.iva_pct, c.impuesto_nombre = 5, "ITBIS"
        c.save()
        servicio.imprimir_comprobante(self.venta, reimpresion=True)
        primero, segundo = (desarmar_escpos(carga, "cp858")[0] for carga, _ in self.backend.recibido)
        self.assertEqual(primero, segundo)
        self.assertTrue(any("IVA 19% incluido" in l for l in segundo))

    def test_el_trabajo_identifica_venta_impresora_usuario_fecha_estado_y_reimpresion(self):
        self.preparar()
        u = User.objects.create_user("c")
        t = servicio.imprimir_comprobante(self.venta, usuario=u, reimpresion=True)
        for campo in ("venta", "impresora", "usuario", "creado", "estado", "reimpresion"):
            self.assertIsNotNone(getattr(t, campo))
        self.assertTrue(t.reimpresion)

    def test_el_historial_sobrevive_a_borrar_la_impresora(self):
        self.preparar()
        t = servicio.imprimir_comprobante(self.venta)
        self.impresora.delete()
        t.refresh_from_db()
        self.assertEqual((t.impresora, t.impresora_nombre, t.backend), (None, "Falsa", "falso"))


# ---------------------------------------------------------------- modelos
class ModeloImpresoraTests(TestCase):
    def test_solo_una_predeterminada(self):
        a = Impresora.objects.create(nombre="A", backend="x", predeterminada=True)
        b = Impresora.objects.create(nombre="B", backend="x", predeterminada=True)
        a.refresh_from_db()
        self.assertEqual((a.predeterminada, b.predeterminada), (False, True))
        self.assertEqual(Impresora.predeterminada_actual(), b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Impresora.objects.filter(pk=a.pk).update(predeterminada=True)     # la base lo impide aunque se salte save()

    def test_se_pueden_tener_varias(self):
        for n in range(3):
            Impresora.objects.create(nombre=f"I{n}", backend="x")
        self.assertEqual(Impresora.objects.count(), 3)
        self.assertIsNone(Impresora.predeterminada_actual())

    def test_el_perfil_sale_de_la_impresora(self):
        i = Impresora(nombre="x", backend="x", columnas=42, codificacion="cp850", escpos_pagina=9, cortar=False)
        self.assertEqual(i.perfil(), PerfilImpresion(columnas=42, codificacion="cp850", escpos_pagina=9, cortar=False))


class FlujoActualIntactoTests(TestCase):
    """La etapa 9.1 no cambia el flujo de ventas: cobrar no crea trabajos de impresión ni impresoras."""

    def test_cobrar_no_imprime_ni_crea_trabajos(self):
        from .models import Producto
        User.objects.create_user("caja", password="x")
        self.client.login(username="caja", password="x")
        p = Producto.objects.create(codigo="1", nombre="Té", precio=1000)
        r = self.client.post("/venta/crear/", json.dumps({"token": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "metodo_pago": "efectivo",
                                                          "items": [{"id": p.id, "cantidad": 1}]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["url"].endswith("?auto=1"))
        self.assertEqual((TrabajoImpresion.objects.count(), Impresora.objects.count()), (0, 0))


# ---------------------------------------------------------------- 7: migración 0010
class MigracionImpresorasTests(TransactionTestCase):
    ANTES, DESPUES = ("caja", "0009_venta_impuesto"), ("caja", "0010_impresoras")

    def tearDown(self):
        from django.db.migrations.executor import MigrationExecutor
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def antes(self):
        from django.db.migrations.executor import MigrationExecutor
        ex = MigrationExecutor(connection)
        ex.migrate([self.ANTES])
        return ex.loader.project_state([self.ANTES]).apps

    def despues(self):
        from django.db.migrations.executor import MigrationExecutor
        MigrationExecutor(connection).migrate([self.DESPUES])

    def test_instalacion_limpia(self):
        apps = self.antes()
        self.assertEqual(apps.get_model("caja", "Config").objects.count(), 0)
        self.despues()
        self.assertEqual((Impresora.objects.count(), TrabajoImpresion.objects.count()), (0, 0))

    def test_convierte_la_impresora_usb_y_conserva_todo_lo_demas(self):
        apps = self.antes()
        apps.get_model("caja", "Config").objects.create(nombre_negocio="Hua Xia", papel="58", imp_vid=" 0x04b8 ", imp_pid="0x0202")
        v = apps.get_model("caja", "Venta").objects.create(neto=84, iva=16, total=100, metodo_pago="efectivo",
                                                           impuesto_nombre="IVA", impuesto_pct=19)
        apps.get_model("caja", "DetalleVenta").objects.create(venta=v, nombre="Té", precio=100, cantidad=1)
        self.despues()
        i = Impresora.objects.get()
        self.assertEqual((i.backend, i.protocolo, i.parametros, i.columnas, i.predeterminada, i.activa),
                         ("usb", "escpos", {"vid": "0x04b8", "pid": "0x0202"}, 32, True, True))
        c = Config.objects.get()                      # Configuración intacta: el flujo actual sigue usando sus campos
        self.assertEqual((c.nombre_negocio, c.papel, c.imp_vid, c.imp_pid), ("Hua Xia", "58", " 0x04b8 ", "0x0202"))
        self.assertEqual((Venta.objects.get().total, DetalleVenta.objects.count()), (100, 1))

    def test_papel_de_80_son_48_columnas(self):
        apps = self.antes()
        apps.get_model("caja", "Config").objects.create(papel="80", imp_vid="0x1", imp_pid="0x2")
        self.despues()
        self.assertEqual(Impresora.objects.get().columnas, 48)

    def test_sin_los_dos_datos_no_se_crea_nada(self):
        for vid, pid in (("0x04b8", ""), ("", "0x0202"), ("", ""), ("  ", "0x1")):
            apps = self.antes()
            apps.get_model("caja", "Config").objects.all().delete()
            apps.get_model("caja", "Config").objects.create(imp_vid=vid, imp_pid=pid)
            self.despues()
            self.assertEqual(Impresora.objects.count(), 0, (vid, pid))

    def test_no_duplica_si_ya_hay_impresoras(self):
        import importlib
        from django.apps import apps as reales
        apps = self.antes()
        apps.get_model("caja", "Config").objects.create(imp_vid="0x1", imp_pid="0x2")
        self.despues()
        convertir = importlib.import_module("caja.migrations.0010_impresoras").convertir_usb_existente
        convertir(reales, None)
        convertir(reales, None)
        self.assertEqual(Impresora.objects.count(), 1)

    def test_volver_atras_y_adelante_no_pierde_datos_de_ventas(self):
        from django.db.migrations.executor import MigrationExecutor
        self.antes()
        self.despues()
        Config.objects.create(imp_vid="0x1", imp_pid="0x2")
        hacer_venta()
        MigrationExecutor(connection).migrate([self.ANTES])           # revertir elimina solo las tablas nuevas
        MigrationExecutor(connection).migrate([self.DESPUES])
        self.assertEqual((Venta.objects.count(), Config.objects.get().imp_vid), (1, "0x1"))


# ---------------------------------------------------------------- formato «documento»: backends que dibujan por su cuenta
class BackendDocumentoFalso(BackendFalso):
    """Imita lo que hará un backend de controlador (GDI): recorre el Documento y «dibuja» respetando alineación y
    tamaño. No usa ninguna biblioteca ni toca Windows: solo demuestra que el contrato lo permite."""
    clave = "falso_doc"
    nombre = "Falso (documento)"

    def __init__(self, **kw):
        super().__init__(formatos=("documento",), **kw)
        self.dibujado = []

    def enviar(self, impresora, carga, nombre_trabajo=""):
        for l in carga.documento.lineas:
            if isinstance(l, Texto):
                self.dibujado.append(("texto", l.texto, l.alinear, l.negrita, l.grande))
            elif isinstance(l, Par):
                self.dibujado.append(("par", l.izq, l.der, l.negrita, l.grande))
            elif isinstance(l, Separador):
                self.dibujado.append(("separador", l.caracter))
        return super().enviar(impresora, carga, nombre_trabajo)


class FormatoDocumentoTests(TestCase):
    """El backend puede recibir el Documento neutro (no solo texto o bytes) y ambos caminos conviven sin tocar ventas."""

    def preparar(self):
        self.bytes_, self.doc_ = BackendFalso(), BackendDocumentoFalso()
        for b in (self.bytes_, self.doc_):
            base.registrar_backend(b, reemplazar=True)
            self.addCleanup(base.desregistrar_backend, b.clave)
        self.imp_escpos = Impresora.objects.create(nombre="Térmica", backend="falso", protocolo="escpos", columnas=32,
                                                   predeterminada=True)
        self.imp_doc = Impresora.objects.create(nombre="Controlador", backend="falso_doc", protocolo="documento",
                                                columnas=48)

    def test_el_renderizador_documento_no_aplana_nada(self):
        doc = Documento((Texto("TOTAL", alinear="centro", negrita=True, grande=True), Par("Neto", "$1", negrita=True),
                         Separador("="), Vacia()))
        perfil = PerfilImpresion(columnas=40)
        carga = RenderizadorDocumento().render(doc, perfil)
        self.assertIsInstance(carga, CargaDocumento)
        self.assertIs(carga.documento, doc)
        self.assertEqual(carga.perfil, perfil)
        self.assertEqual(carga.documento.lineas[0], Texto("TOTAL", alinear="centro", negrita=True, grande=True))
        # el camino de texto, en cambio, ya no distingue alineación, negrita ni tamaño: solo quedan espacios
        plano = RenderizadorTexto().render(doc, perfil)
        self.assertIsInstance(plano, str)
        self.assertNotIsInstance(plano, CargaDocumento)

    def test_los_tres_protocolos_estan_registrados(self):
        self.assertEqual(renderizadores.protocolos_disponibles(), ["documento", "escpos", "texto"])
        self.assertEqual(renderizadores.obtener_renderizador("documento").formato, "documento")

    def test_un_backend_de_documento_recibe_el_documento_del_comprobante(self):
        self.preparar()
        v = hacer_venta(descuento=500, nota="Mesa 2")
        t = servicio.imprimir_comprobante(v, self.imp_doc)
        self.assertEqual(t.estado, "enviado")
        carga, nombre = self.doc_.recibido[0]
        self.assertIsInstance(carga, CargaDocumento)
        self.assertEqual(carga.documento, documento_comprobante(v, Config.actual()))     # el documento completo, intacto
        self.assertEqual(carga.perfil, self.imp_doc.perfil())
        self.assertEqual(carga.perfil.columnas, 48)
        self.assertEqual(nombre, f"Comprobante N° {v.pk}")

    def test_el_backend_de_documento_ve_alineacion_y_estructura_que_el_texto_pierde(self):
        self.preparar()
        servicio.imprimir_comprobante(hacer_venta(), self.imp_doc)
        tipos = {op[0] for op in self.doc_.dibujado}
        self.assertEqual(tipos, {"texto", "par", "separador"})
        self.assertIn("centro", {op[2] for op in self.doc_.dibujado if op[0] == "texto"})
        pares = [op for op in self.doc_.dibujado if op[0] == "par"]
        self.assertIn(("par", "TOTAL PAGADO", "$11.900", False, False), pares)      # etiqueta y valor, sin relleno de espacios

    def test_ambos_caminos_conviven_con_la_misma_venta(self):
        self.preparar()
        v = hacer_venta()
        antes = (Venta.objects.values().get(pk=v.pk), list(DetalleVenta.objects.values()))
        a = servicio.imprimir_comprobante(v, self.imp_escpos)
        b = servicio.imprimir_comprobante(v, self.imp_doc)
        self.assertEqual((a.estado, b.estado), ("enviado", "enviado"))
        self.assertEqual((a.impresora, b.impresora), (self.imp_escpos, self.imp_doc))
        # el camino ESC/POS sigue entregando exactamente los mismos bytes que el renderizador
        esperado = RenderizadorEscPos().render(documento_comprobante(v, Config.actual()), self.imp_escpos.perfil())
        self.assertEqual(self.bytes_.recibido[0][0], esperado)
        # y los dos salen del MISMO documento
        self.assertEqual(self.doc_.recibido[0][0].documento, documento_comprobante(v, Config.actual()))
        # la venta no se tocó
        self.assertEqual((Venta.objects.values().get(pk=v.pk), list(DetalleVenta.objects.values())), antes)
        self.assertEqual(Venta.objects.count(), 1)

    def test_el_servicio_trata_igual_a_los_tres_formatos(self):
        """Mismo servicio, mismo registro de trabajos y misma regla anti-duplicados, sea cual sea el formato."""
        self.preparar()
        v = hacer_venta()
        for imp in (self.imp_escpos, self.imp_doc):
            t1 = servicio.imprimir_comprobante(v, imp)
            t2 = servicio.imprimir_comprobante(v, imp)
            self.assertEqual(t1.pk, t2.pk)
        self.assertEqual((len(self.bytes_.recibido), len(self.doc_.recibido)), (1, 1))
        self.assertEqual(TrabajoImpresion.objects.count(), 2)

    def test_formato_incompatible_en_los_dos_sentidos(self):
        self.preparar()
        v = hacer_venta()
        Impresora.objects.filter(pk=self.imp_doc.pk).update(protocolo="escpos")          # bytes → backend de documento
        t = servicio.imprimir_comprobante(v, Impresora.objects.get(pk=self.imp_doc.pk))
        self.assertEqual(t.codigo_error, "formato_incompatible")
        Impresora.objects.filter(pk=self.imp_escpos.pk).update(protocolo="documento")    # documento → backend de bytes
        t = servicio.imprimir_comprobante(v, Impresora.objects.get(pk=self.imp_escpos.pk))
        self.assertEqual(t.codigo_error, "formato_incompatible")
        self.assertEqual((self.bytes_.recibido, self.doc_.recibido), ([], []))

    def test_error_de_un_backend_de_documento_se_clasifica_igual(self):
        self.preparar()
        self.doc_.error = PermissionError("sin acceso a la impresora")
        t = servicio.imprimir_comprobante(hacer_venta(), self.imp_doc)
        self.assertEqual((t.estado, t.codigo_error), ("error", "sin_permisos"))

    def test_el_renderizador_escpos_no_cambio(self):
        """Regresión byte a byte: inicializar, página 858, texto, avance de 6 y corte."""
        doc = Documento((Texto("Hola"),))
        self.assertEqual(RenderizadorEscPos().render(doc, PerfilImpresion(columnas=32)),
                         b"\x1b@\x1bt\x13Hola\n\x1bd\x06\x1dV\x00")

    def test_la_logica_de_ventas_no_conoce_los_backends(self):
        import inspect
        from . import views
        self.assertNotIn("impresoras", inspect.getsource(views))
