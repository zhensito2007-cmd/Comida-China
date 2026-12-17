"""Interfaz común de los backends de impresión y su registro.

Un backend es solo un TRANSPORTE: recibe lo que produjo el renderizador (bytes, texto o el Documento neutro) y lo entrega. No arma comprobantes
ni conoce ventas. Para agregar uno (Windows, red, USB, serie…) basta una clase que cumpla esta interfaz y registrarla;
la lógica de ventas no cambia."""
from .resultados import CodigoError, Diagnostico, ErrorImpresion, EstadoImpresora, EstadoTrabajo


class Backend:
    clave = ""                                  # identificador estable que se guarda en Impresora.backend
    nombre = ""                                 # nombre para mostrar
    formatos = ("bytes",)                       # lo que acepta: «bytes» (ESC/POS…), «texto» o «documento» (CargaDocumento:
                                                # el Documento neutro, para backends que dibujan con alineación y tamaños)
    niveles = (EstadoTrabajo.ENVIADO,)          # lo más alto que puede garantizar; el servicio no acepta más que esto

    def validar_parametros(self, parametros):
        """Lista de problemas de la configuración (vacía = válida)."""
        return []

    def enviar(self, impresora, carga, nombre_trabajo=""):
        """Entrega `carga` y devuelve un ResultadoEnvio. Ante un fallo, lanza ErrorImpresion."""
        raise NotImplementedError

    def probar_conexion(self, impresora):
        return Diagnostico(None, "Este tipo de conexión no puede comprobarse sin imprimir.")

    def consultar_estado(self, impresora):
        return EstadoImpresora()                # todo desconocido: no se inventa un estado

    def listar_destinos(self):
        return []


_BACKENDS = {}


def registrar_backend(backend, reemplazar=False):
    if not backend.clave:
        raise ValueError("El backend no tiene clave.")
    if backend.clave in _BACKENDS and not reemplazar:
        raise ValueError(f"Ya existe un backend «{backend.clave}».")
    _BACKENDS[backend.clave] = backend


def desregistrar_backend(clave):
    _BACKENDS.pop(clave, None)


def obtener_backend(clave):
    try:
        return _BACKENDS[clave]
    except KeyError:
        raise ErrorImpresion(CodigoError.BACKEND_NO_DISPONIBLE,
                             "Este tipo de conexión todavía no está disponible en esta instalación.",
                             f"backend={clave!r}; registrados: {sorted(_BACKENDS)}")


def backends_registrados():
    return sorted(_BACKENDS)
