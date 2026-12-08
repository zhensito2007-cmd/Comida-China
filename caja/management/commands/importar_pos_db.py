import sqlite3

from django.core.management.base import BaseCommand, CommandError

from caja.models import Categoria, Config, Producto


class Command(BaseCommand):
    help = "Importa productos, categorías y datos del negocio desde el pos.db del programa de escritorio."

    def add_arguments(self, parser):
        parser.add_argument("ruta", help="Ruta al archivo pos.db")

    def handle(self, *args, ruta, **opts):
        try:
            db = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)
            db.row_factory = sqlite3.Row
            filas = db.execute("SELECT * FROM productos").fetchall()
        except sqlite3.Error as e:
            raise CommandError(f"No pude leer {ruta}: {e}")

        n = 0
        for r in filas:
            k = r.keys()
            if "es_menu" in k and r["es_menu"]:
                continue  # los menús compuestos aún no existen en la versión web
            cat = None
            if r["categoria"]:
                cat, _ = Categoria.objects.get_or_create(nombre=r["categoria"])
            vp = r["var_precio"] if "var_precio" in k else None
            Producto.objects.update_or_create(codigo=r["codigo"], defaults={
                "nombre": r["nombre"], "precio": round(r["precio"]), "categoria": cat,
                "var_nombre": (r["var_nombre"] or "") if "var_nombre" in k else "",
                "var_precio": round(vp) if vp is not None else None,
            })
            n += 1

        cfg = Config.actual()
        try:
            datos = dict(db.execute("SELECT clave, valor FROM config").fetchall())
        except sqlite3.Error:
            datos = {}
        for campo, clave in (("nombre_negocio", "nombre_negocio"), ("nombre_jefe", "nombre_jefe"),
                             ("rut", "rut"), ("direccion", "direccion"), ("telefono", "telefono"),
                             ("mensaje_final", "mensaje_final"), ("papel", "papel"),
                             ("imp_vid", "imp_vid"), ("imp_pid", "imp_pid")):
            if datos.get(clave):
                setattr(cfg, campo, datos[clave])
        if datos.get("impuesto"):
            try:
                cfg.iva_pct = float(datos["impuesto"])
            except ValueError:
                pass
        cfg.save()
        self.stdout.write(self.style.SUCCESS(f"{n} productos importados y configuración copiada."))
