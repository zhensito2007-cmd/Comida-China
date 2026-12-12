"""Respaldos de la base SQLite: copia consistente aunque el sistema esté en uso (API de respaldo de SQLite,
no se copia el archivo a mano) y restauración que protege antes la base actual."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connection

MANTENER = 30
PATRON = "respaldo-*.sqlite3"


class ErrorRespaldo(Exception):
    pass


def carpeta():
    return Path(os.environ.get("RESPALDOS_DIR") or settings.BASE_DIR / "respaldos")


def base_actual():
    return Path(str(connection.settings_dict["NAME"]))


def _tablas(ruta):
    """Revisa que el archivo sea una base SQLite íntegra y devuelve sus tablas."""
    try:
        con = sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ErrorRespaldo("El archivo está dañado (falló la revisión de integridad).")
            return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error as e:
        raise ErrorRespaldo(f"No es una base de datos válida: {e}")


def _copiar(origen, destino, un_solo_archivo=False):
    """Copia página por página con la API de SQLite; cierra siempre las conexiones (Windows bloquea archivos)."""
    src = dst = None
    try:
        src, dst = sqlite3.connect(str(origen)), sqlite3.connect(str(destino))
        src.backup(dst)
        if un_solo_archivo:      # el respaldo debe ser un único archivo (sin -wal ni -shm al lado)
            dst.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.Error as e:
        raise ErrorRespaldo(f"No se pudo copiar la base: {e}")
    finally:
        if dst:
            dst.close()
        if src:
            src.close()


def listar():
    archivos = sorted(carpeta().glob(PATRON), key=lambda p: p.name, reverse=True)
    return [{"nombre": p.name, "ruta": p, "kb": max(1, p.stat().st_size // 1024),
             "fecha": datetime.fromtimestamp(p.stat().st_mtime)} for p in archivos]


def crear_respaldo(motivo="manual"):
    """Crea un respaldo nuevo, lo verifica y conserva solo los últimos MANTENER. Devuelve su ruta."""
    origen = base_actual()
    if not origen.is_file():
        raise ErrorRespaldo("Aún no existe la base de datos.")
    carpeta().mkdir(parents=True, exist_ok=True)
    base = f"respaldo-{datetime.now():%Y%m%d-%H%M%S}-{motivo}"
    destino, n = carpeta() / f"{base}.sqlite3", 1
    while destino.exists():
        n += 1
        destino = carpeta() / f"{base}-{n}.sqlite3"
    parcial = destino.with_suffix(".parcial")          # nunca queda a medias con aspecto de respaldo válido
    try:
        _copiar(origen, parcial, un_solo_archivo=True)
        _tablas(parcial)
        parcial.replace(destino)
    except Exception:
        parcial.unlink(missing_ok=True)
        raise
    for viejo in listar()[MANTENER:]:
        viejo["ruta"].unlink(missing_ok=True)
    return destino


def restaurar(archivo):
    """Reemplaza la base actual por el respaldo, previa copia de seguridad de la actual. Devuelve esa copia."""
    archivo = Path(archivo)
    if not archivo.is_file():
        raise ErrorRespaldo(f"No existe el archivo {archivo}")
    if "caja_venta" not in _tablas(archivo):
        raise ErrorRespaldo("El archivo no parece un respaldo de este sistema.")
    destino = base_actual()
    seguridad = crear_respaldo("antes-de-restaurar") if destino.is_file() else None
    _copiar(archivo, destino)
    _tablas(destino)
    return seguridad
