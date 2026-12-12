"""Respaldos de la base SQLite: copia consistente aunque el sistema esté en uso (API de respaldo de SQLite,
no se copia el archivo a mano) y restauración que protege antes la base actual."""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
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


def hay_base():
    """¿Hay una base con contenido que proteger? Un archivo ausente, vacío o sin tablas (Django lo crea al arrancar
    cualquier comando, p. ej. en un PC nuevo) no cuenta. Si existe pero no se puede leer, cuenta como que sí hay."""
    ruta = base_actual()
    if not ruta.is_file() or ruta.stat().st_size == 0:
        return False
    try:
        con = _abrir_solo_lectura(ruta)
        try:
            return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone() is not None
        finally:
            con.close()
    except sqlite3.Error:
        return True


def _abrir_solo_lectura(ruta):
    return sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)


def _esquema_esperado(aplicadas):
    """{tabla: {columnas}} que debe tener una base con exactamente esas migraciones aplicadas, según las
    migraciones de este código. Así un respaldo antiguo (con menos migraciones) también es válido."""
    from django.db.migrations.loader import MigrationLoader
    loader = MigrationLoader(None, ignore_no_migrations=True)      # sin leer la base actual
    estado = loader.project_state(nodes=list(aplicadas))
    esperado = {}
    for modelo in estado.apps.get_models():
        esperado[modelo._meta.db_table] = {f.column for f in modelo._meta.local_concrete_fields}
        for m2m in modelo._meta.local_many_to_many:
            if m2m.remote_field.through._meta.auto_created:
                t = m2m.remote_field.through
                esperado[t._meta.db_table] = {f.column for f in t._meta.local_concrete_fields}
    return esperado


def validar_respaldo(ruta):
    """Comprueba que el archivo sea una base SQLite íntegra y del esquema de ESTE sistema (Django + app):
    migraciones conocidas, y todas las tablas y columnas que esas migraciones crean. Lanza ErrorRespaldo."""
    try:
        con = _abrir_solo_lectura(ruta)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ErrorRespaldo("El archivo está dañado (falló la revisión de integridad).")
            tablas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "django_migrations" not in tablas:
                raise ErrorRespaldo("No es una base de este sistema (falta el historial de migraciones de Django).")
            aplicadas = {(a, n) for a, n in con.execute("SELECT app, name FROM django_migrations")}
            columnas = {t: {r[1] for r in con.execute(f'PRAGMA table_info("{t}")')} for t in tablas}
        finally:
            con.close()
    except sqlite3.Error as e:
        raise ErrorRespaldo(f"No es una base de datos válida: {e}")

    from django.db.migrations.loader import MigrationLoader
    conocidas = MigrationLoader(None, ignore_no_migrations=True).graph.nodes
    nuevas = sorted(f"{a}.{n}" for a, n in aplicadas if a in {k[0] for k in conocidas} and (a, n) not in conocidas)
    if nuevas:
        raise ErrorRespaldo("El respaldo es de una versión más nueva del sistema (migraciones desconocidas: "
                            + ", ".join(nuevas[:3]) + "). Actualiza el programa antes de restaurarlo.")
    validas = {k for k in aplicadas if k in conocidas}
    for imprescindible in (("auth", "0001_initial"), ("caja", "0001_initial")):
        if imprescindible not in validas:
            raise ErrorRespaldo(f"El respaldo no tiene la migración {imprescindible[0]}.{imprescindible[1]}: "
                                "no corresponde a una base de este sistema.")
    _validar_historial(validas, columnas)
    faltan = []
    for tabla, cols in _esquema_esperado(validas).items():
        if tabla not in columnas:
            faltan.append(f"tabla {tabla}")
        else:
            faltan += [f"{tabla}.{c}" for c in sorted(cols - columnas[tabla])]
    if faltan:
        raise ErrorRespaldo("El respaldo está incompleto o es incompatible (falta: " + ", ".join(faltan[:5])
                            + ("…" if len(faltan) > 5 else "") + ").")


def _validar_historial(validas, columnas):
    """Coherencia entre `django_migrations` y el esquema físico (Lanza ErrorRespaldo):
    1) cada migración registrada tiene registradas TODAS sus dependencias (como `check_consistent_history`);
    2) no existen tablas ni columnas que solo crea una migración que NO está registrada. Un respaldo antiguo
       legítimo no las tiene (su esquema es anterior); uno al que le borraron el registro sí."""
    from django.db.migrations.loader import MigrationLoader
    grafo = MigrationLoader(None, ignore_no_migrations=True).graph
    sin_registro = sorted({f"{a}.{n}" for k in validas for a, n in grafo.forwards_plan(k) if (a, n) not in validas})
    if sin_registro:
        raise ErrorRespaldo("El historial de migraciones del respaldo es inconsistente (faltan registros: "
                            + ", ".join(sin_registro[:3]) + ("…" if len(sin_registro) > 3 else "") + ").")
    esperado = _esquema_esperado(validas)
    sobran = []
    for tabla, cols in _esquema_esperado(set(grafo.nodes)).items():
        if tabla not in esperado:
            if tabla in columnas:
                sobran.append(f"tabla {tabla}")
        elif tabla in columnas:
            sobran += [f"{tabla}.{c}" for c in sorted((cols - esperado[tabla]) & columnas[tabla])]
    if sobran:
        raise ErrorRespaldo("El historial de migraciones del respaldo es inconsistente: el esquema contiene "
                            + ", ".join(sobran[:5]) + ("…" if len(sobran) > 5 else "")
                            + " pero la migración que lo crea no está registrada.")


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
        validar_respaldo(parcial)
        parcial.replace(destino)
    except Exception:
        parcial.unlink(missing_ok=True)
        raise
    for viejo in listar()[MANTENER:]:
        viejo["ruta"].unlink(missing_ok=True)
    return destino


def probar_migraciones(ruta):
    """Aplica las migraciones pendientes sobre una COPIA temporal del respaldo (nada más se toca) y lanza
    ErrorRespaldo si fallan. Cubre lo que el examen del esquema no puede ver (migraciones que solo alteran
    campos o mueven datos): así un respaldo que luego no podría migrarse nunca reemplaza la base actual."""
    with tempfile.TemporaryDirectory() as d:
        copia = Path(d) / "prueba.sqlite3"
        _copiar(ruta, copia, un_solo_archivo=True)
        try:
            r = subprocess.run([sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "migrate", "--noinput", "-v0"],
                               capture_output=True, text=True, timeout=300, cwd=str(settings.BASE_DIR),
                               env={**os.environ, "DB_PATH": str(copia)})
        except (OSError, subprocess.SubprocessError) as e:
            raise ErrorRespaldo(f"No se pudo comprobar que el respaldo se pueda actualizar ({e}). No se restauró nada.")
    if r.returncode != 0:
        detalle = (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:200]
        raise ErrorRespaldo("El respaldo no se puede actualizar a esta versión del sistema (fallaron las migraciones "
                            f"pendientes en una copia de prueba: {detalle}). No se restauró nada.")


def _recuperar(seguridad, destino):
    """Devuelve la base anterior. Primero con la API de SQLite; si la base quedó tan rota que ni eso sirve,
    reemplaza el archivo completo por la copia de seguridad (que es un único archivo autocontenido)."""
    try:
        _copiar(seguridad, destino)
        validar_respaldo(destino)
        return
    except Exception:
        pass
    for sufijo in ("-wal", "-shm", "-journal"):
        Path(str(destino) + sufijo).unlink(missing_ok=True)
    shutil.copyfile(seguridad, destino)
    validar_respaldo(destino)


def _proteger_base_actual():
    """Copia de seguridad de la base actual antes de reemplazarla. Si está dañada (justo cuando se quiere
    restaurar) y no puede respaldarse con validación, se conserva una copia cruda del archivo."""
    try:
        return crear_respaldo("antes-de-restaurar"), False
    except ErrorRespaldo:
        destino = carpeta() / f"base-danada-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"     # no se confunde con un respaldo
        carpeta().mkdir(parents=True, exist_ok=True)
        actual = base_actual()
        shutil.copyfile(actual, destino)
        for sufijo in ("-wal", "-shm"):
            if Path(str(actual) + sufijo).is_file():
                shutil.copyfile(str(actual) + sufijo, str(destino) + sufijo)
        return destino, True


def restaurar(archivo):
    """Reemplaza la base actual por el respaldo. Antes lo valida por completo y guarda una copia de seguridad
    de la base actual; si algo falla durante el reemplazo, recupera sola la base anterior.
    Devuelve la ruta de esa copia de seguridad."""
    archivo = Path(archivo)
    if not archivo.is_file():
        raise ErrorRespaldo(f"No existe el archivo {archivo}")
    validar_respaldo(archivo)                  # si no pasa, no se toca nada
    probar_migraciones(archivo)                # ni si sus migraciones pendientes no se pueden aplicar
    destino = base_actual()
    existia = hay_base()
    seguridad, danada = _proteger_base_actual() if existia else (None, False)
    try:
        if danada:                    # ya quedó guardada una copia cruda; la API de SQLite no escribe sobre un archivo roto
            for sufijo in ("", "-wal", "-shm", "-journal"):
                Path(str(destino) + sufijo).unlink(missing_ok=True)
        _copiar(archivo, destino)
        validar_respaldo(destino)
    except Exception as error:
        try:
            if seguridad:
                _recuperar(seguridad, destino)
            elif not existia:
                destino.unlink(missing_ok=True)
        except Exception:
            raise ErrorRespaldo(f"La restauración falló ({error}) y NO se pudo recuperar la base anterior automáticamente. "
                                f"Tu copia de seguridad está en: {seguridad}")
        raise ErrorRespaldo(f"La restauración falló ({error}). Se recuperó la base anterior: no se perdió nada.")
    return seguridad
