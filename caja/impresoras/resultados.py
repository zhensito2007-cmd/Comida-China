"""Estados, resultados y errores comunes a todos los backends.

Hay que distinguir tres cosas que NO son lo mismo (Microsoft lo advierte para su propio spooler: «el trabajo se envió a
la impresora, pero puede que aún no se haya impreso»):

    ENVIADO           los bytes se entregaron al transporte (socket, puerto, spooler…). Nada más.
    ACEPTADO_SPOOLER  un sistema de impresión (p. ej. el de Windows) aceptó el trabajo y le dio un número.
    CONFIRMADO        la impresora confirmó la impresión. Está reservado: ningún backend previsto hoy lo produce, y un
                      backend solo puede devolverlo si lo declara en `niveles` (lo comprueba el servicio).
"""
from dataclasses import dataclass, field
from enum import Enum


class EstadoTrabajo(str, Enum):
    PENDIENTE = "pendiente"                # creado; todavía no se sabe qué pasó
    ENVIADO = "enviado"
    ACEPTADO_SPOOLER = "aceptado_spooler"
    CONFIRMADO = "confirmado"
    ERROR = "error"

    @property
    def etiqueta(self):
        return ETIQUETAS_ESTADO[self]

    @property
    def mensaje_usuario(self):
        return MENSAJES_ESTADO[self]


ETIQUETAS_ESTADO = {
    EstadoTrabajo.PENDIENTE: "En curso",
    EstadoTrabajo.ENVIADO: "Enviado a la impresora",
    EstadoTrabajo.ACEPTADO_SPOOLER: "Aceptado por el sistema de impresión",
    EstadoTrabajo.CONFIRMADO: "Impresión confirmada",
    EstadoTrabajo.ERROR: "Error",
}

# Lo único que se le puede decir a la persona según hasta dónde se llegó (nunca «se imprimió» si solo se envió).
MENSAJES_ESTADO = {
    EstadoTrabajo.PENDIENTE: "Enviando a la impresora…",
    EstadoTrabajo.ENVIADO: "Enviado a la impresora. No hay confirmación de que haya salido.",
    EstadoTrabajo.ACEPTADO_SPOOLER: "El sistema de impresión aceptó el trabajo; eso no confirma que haya salido.",
    EstadoTrabajo.CONFIRMADO: "La impresora confirmó la impresión.",
    EstadoTrabajo.ERROR: "No se pudo imprimir.",
}

NIVELES_DE_EXITO = (EstadoTrabajo.ENVIADO, EstadoTrabajo.ACEPTADO_SPOOLER, EstadoTrabajo.CONFIRMADO)


class CodigoError(str, Enum):
    NO_CONFIGURADA = "no_configurada"                  # no hay impresora, o faltan datos para usarla
    IMPRESORA_INACTIVA = "impresora_inactiva"
    BACKEND_NO_DISPONIBLE = "backend_no_disponible"    # el transporte elegido no existe en esta instalación
    PROTOCOLO_NO_SOPORTADO = "protocolo_no_soportado"
    FORMATO_INCOMPATIBLE = "formato_incompatible"      # el protocolo produce bytes y el backend solo acepta texto (o al revés)
    DESTINO_NO_ENCONTRADO = "destino_no_encontrado"    # la impresora, el puerto o el dispositivo no está
    IMPRESORA_NO_LISTA = "impresora_no_lista"          # existe, pero el sistema informa que no puede imprimir ahora
                                                       # (desconectada, en pausa, sin papel, tapa abierta…)
    CONEXION_RECHAZADA = "conexion_rechazada"
    TIEMPO_AGOTADO = "tiempo_agotado"
    SIN_PERMISOS = "sin_permisos"
    ENVIO_FALLIDO = "envio_fallido"
    RESULTADO_INVALIDO = "resultado_invalido"          # un backend devolvió algo que no puede afirmar (fallo de programación)
    INTERRUMPIDO = "interrumpido"                      # el trabajo quedó a medias: no se sabe si salió
    ERROR_INTERNO = "error_interno"


class ErrorImpresion(Exception):
    """Fallo de impresión ya clasificado. `mensaje` es para la persona; `detalle`, para quien diagnostica."""

    def __init__(self, codigo, mensaje, detalle="", reintentable=False):
        super().__init__(mensaje)
        self.codigo = CodigoError(codigo)
        self.mensaje = mensaje
        self.detalle = detalle
        self.reintentable = reintentable


def clasificar_excepcion(e):
    """Convierte una excepción cualquiera en ErrorImpresion (los backends deberían lanzar ErrorImpresion; esto es la red
    de seguridad para lo que no previeron)."""
    if isinstance(e, ErrorImpresion):
        return e
    detalle = f"{type(e).__name__}: {e}"
    if isinstance(e, TimeoutError):
        return ErrorImpresion(CodigoError.TIEMPO_AGOTADO, "La impresora no respondió a tiempo.", detalle, True)
    if isinstance(e, ConnectionRefusedError):
        return ErrorImpresion(CodigoError.CONEXION_RECHAZADA, "La impresora rechazó la conexión.", detalle, True)
    if isinstance(e, PermissionError):
        return ErrorImpresion(CodigoError.SIN_PERMISOS, "No hay permisos para usar la impresora.", detalle, False)
    if isinstance(e, FileNotFoundError):
        return ErrorImpresion(CodigoError.DESTINO_NO_ENCONTRADO, "No se encontró la impresora o el puerto.", detalle, True)
    if isinstance(e, OSError):
        return ErrorImpresion(CodigoError.ENVIO_FALLIDO, "No se pudo enviar el trabajo a la impresora.", detalle, True)
    return ErrorImpresion(CodigoError.ERROR_INTERNO, "Error inesperado al imprimir.", detalle, False)


@dataclass(frozen=True)
class ResultadoEnvio:
    """Lo que un backend afirma haber conseguido. `nivel` es el más alto que puede garantizar, nunca más."""
    nivel: EstadoTrabajo = EstadoTrabajo.ENVIADO
    detalle: str = ""          # texto técnico opcional
    referencia: str = ""       # p. ej. el número de trabajo del spooler


@dataclass(frozen=True)
class Diagnostico:
    """Resultado de probar la conexión. ok=None significa «este backend no puede comprobarlo»."""
    ok: object = None
    mensaje: str = ""
    detalles: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class EstadoImpresora:
    """None = desconocido. Un backend sin canal de lectura devuelve todo desconocido (no se inventa un estado)."""
    en_linea: object = None
    sin_papel: object = None
    tapa_abierta: object = None
    detalle: str = ""


@dataclass(frozen=True)
class Destino:
    """Un dispositivo elegible dentro de un backend (p. ej. una impresora instalada en Windows)."""
    id: str
    nombre: str
