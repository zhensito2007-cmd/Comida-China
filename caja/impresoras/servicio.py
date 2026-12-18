"""Servicio central de impresión: lo único que debe llamar la lógica de ventas.

    trabajo = imprimir_comprobante(venta, usuario=request.user)

Garantías:
  * La venta no se toca: solo se lee. Un fallo de impresión queda en un TrabajoImpresion con estado «error»; el
    servicio no lanza por fallos de impresión (devuelve el trabajo). Llamarlo FUERA de la transacción de la venta.
  * Sin duplicados: la misma `clave` devuelve el mismo trabajo; y la primera impresión de una venta en una impresora
    no se repite mientras no haya fallado (reimprimir es explícito: reimpresion=True).
  * Nunca se afirma más de lo conseguido: el estado es el que el backend garantiza y declara en `niveles`.
  * No se mantiene ninguna transacción abierta mientras se habla con la impresora."""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Config, Impresora, TrabajoImpresion
from . import windows  # noqa: F401  (al importarse registra los backends windows_raw y windows_driver)
from .base import obtener_backend
from .documento import documento_comprobante
from .renderizadores import obtener_renderizador
from .resultados import (CodigoError, ErrorImpresion, EstadoTrabajo, NIVELES_DE_EXITO, ResultadoEnvio,
                         clasificar_excepcion)

# Un trabajo «en curso» más viejo que esto se da por interrumpido (el servidor se cerró a mitad, p. ej.).
TIEMPO_MAXIMO_EN_CURSO = timedelta(minutes=2)


def _marcar_error(trabajo, error):
    trabajo.estado = EstadoTrabajo.ERROR.value
    trabajo.codigo_error = error.codigo.value
    trabajo.mensaje = error.mensaje[:300]
    trabajo.detalle = error.detalle
    trabajo.reintentable = error.reintentable
    trabajo.finalizado = timezone.now()
    trabajo.save(update_fields=["estado", "codigo_error", "mensaje", "detalle", "reintentable", "finalizado"])


def _cerrar_interrumpidos(venta, impresora):
    limite = timezone.now() - TIEMPO_MAXIMO_EN_CURSO
    for t in TrabajoImpresion.objects.filter(venta=venta, impresora=impresora, estado=EstadoTrabajo.PENDIENTE.value,
                                             creado__lt=limite):
        _marcar_error(t, ErrorImpresion(
            CodigoError.INTERRUMPIDO, "La impresión quedó a medias: no se sabe si salió. Revisa el papel antes de repetirla.",
            "El trabajo siguió «en curso» más de %s." % TIEMPO_MAXIMO_EN_CURSO, True))


def _crear_trabajo(venta, impresora, usuario, reimpresion, clave):
    """(trabajo, nuevo). Si ya hay uno equivalente, lo devuelve en lugar de crear otro."""
    _cerrar_interrumpidos(venta, impresora)
    if not reimpresion:
        previo = (TrabajoImpresion.objects.filter(venta=venta, impresora=impresora, reimpresion=False)
                  .exclude(estado=EstadoTrabajo.ERROR.value).first())
        if previo:
            return previo, False
    else:                                          # doble clic en «Reimprimir» con un trabajo todavía en curso
        previo = TrabajoImpresion.objects.filter(venta=venta, impresora=impresora, reimpresion=True,
                                                 estado=EstadoTrabajo.PENDIENTE.value).first()
        if previo:
            return previo, False
    try:
        with transaction.atomic():
            return TrabajoImpresion.objects.create(
                venta=venta, impresora=impresora, impresora_nombre=impresora.nombre, backend=impresora.backend,
                usuario=usuario, reimpresion=reimpresion, clave=clave or None), True
    except IntegrityError:                         # otra petición lo creó justo ahora (clave o primera impresión)
        existente = TrabajoImpresion.objects.filter(clave=clave).first() if clave else None
        existente = existente or (TrabajoImpresion.objects.filter(venta=venta, impresora=impresora, reimpresion=reimpresion)
                                  .exclude(estado=EstadoTrabajo.ERROR.value).first())
        if existente:
            return existente, False
        raise


def _ejecutar(trabajo, venta, impresora):
    try:
        if not impresora.activa:
            raise ErrorImpresion(CodigoError.IMPRESORA_INACTIVA, "La impresora está desactivada.", f"impresora={impresora.pk}")
        renderizador = obtener_renderizador(impresora.protocolo)
        backend = obtener_backend(impresora.backend)
        if renderizador.formato not in backend.formatos:
            raise ErrorImpresion(
                CodigoError.FORMATO_INCOMPATIBLE, "Esa conexión no sirve para ese tipo de impresora.",
                f"el protocolo «{impresora.protocolo}» produce {renderizador.formato} y «{backend.clave}» acepta {backend.formatos}")
        problemas = backend.validar_parametros(impresora.parametros)
        if problemas:
            raise ErrorImpresion(CodigoError.NO_CONFIGURADA, "La impresora no está bien configurada.", "; ".join(problemas))
        carga = renderizador.render(documento_comprobante(venta, Config.actual()), impresora.perfil())
        resultado = backend.enviar(impresora, carga, nombre_trabajo=f"Comprobante N° {venta.pk}")
        if (not isinstance(resultado, ResultadoEnvio) or resultado.nivel not in NIVELES_DE_EXITO
                or resultado.nivel not in backend.niveles):
            raise ErrorImpresion(CodigoError.RESULTADO_INVALIDO, "La conexión devolvió un resultado que no se puede confirmar.",
                                 f"backend={backend.clave}; resultado={resultado!r}; niveles declarados={backend.niveles}")
    except Exception as e:                         # incluye ErrorImpresion; el resto se clasifica
        _marcar_error(trabajo, clasificar_excepcion(e))
        return
    trabajo.estado = resultado.nivel.value
    trabajo.mensaje = resultado.nivel.mensaje_usuario
    trabajo.detalle = resultado.detalle
    trabajo.referencia = resultado.referencia[:80]
    trabajo.finalizado = timezone.now()
    trabajo.save(update_fields=["estado", "mensaje", "detalle", "referencia", "finalizado"])


def imprimir_comprobante(venta, impresora=None, usuario=None, *, reimpresion=False, clave=None):
    """Imprime el comprobante de `venta` y devuelve el TrabajoImpresion (con su estado final).

    impresora   la elegida; si es None, la predeterminada.
    reimpresion True si la venta ya se imprimió y se quiere otra copia (nunca crea una venta nueva).
    clave       cualquier texto único por intención (p. ej. un uuid por pantalla): repetir la misma devuelve el mismo
                trabajo sin volver a enviar."""
    if clave:
        existente = TrabajoImpresion.objects.filter(clave=clave).first()
        if existente:
            return existente
    if impresora is None:
        impresora = Impresora.predeterminada_actual()
    if impresora is None:
        trabajo = TrabajoImpresion.objects.create(venta=venta, usuario=usuario, reimpresion=reimpresion,
                                                  clave=clave or None)
        _marcar_error(trabajo, ErrorImpresion(CodigoError.NO_CONFIGURADA, "No hay ninguna impresora configurada.", "", False))
        return trabajo
    trabajo, nuevo = _crear_trabajo(venta, impresora, usuario, reimpresion, clave)
    if nuevo:
        _ejecutar(trabajo, venta, impresora)
    return trabajo
