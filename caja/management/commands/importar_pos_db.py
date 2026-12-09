import sqlite3

from django.core.management.base import BaseCommand, CommandError

from caja.models import Categoria, Config, Menu, MenuItem, Producto


class Command(BaseCommand):
    help = "Importa productos, categorías y datos del negocio desde el pos.db del programa de escritorio."

    def add_arguments(self, parser):
        parser.add_argument("ruta", help="Ruta al archivo pos.db")

    def handle(self, *args, ruta, **opts):
        try:
            db = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True)
        except sqlite3.Error as e:
            raise CommandError(f"No pude leer {ruta}: {e}")
        try:
            self._importar(db, ruta)
        finally:
            db.close()      # en Windows el archivo queda bloqueado mientras la conexión siga abierta

    def _importar(self, db, ruta):
        try:
            db.row_factory = sqlite3.Row
            filas = db.execute("SELECT * FROM productos").fetchall()
        except sqlite3.Error as e:
            raise CommandError(f"No pude leer {ruta}: {e}")

        n, menus_pos = 0, []
        for r in filas:
            k = r.keys()
            if "es_menu" in k and r["es_menu"]:
                menus_pos.append(r)   # en pos.py un menú es un producto con es_menu=1
                continue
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

        n_menus = self._importar_menus(db, menus_pos)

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
        self.stdout.write(self.style.SUCCESS(f"{n} productos y {n_menus} menús importados; configuración copiada."))

    def _importar_menus(self, db, menus_pos):
        try:
            comp = db.execute("SELECT menu, item, variante, cantidad FROM menu_items").fetchall()
        except sqlite3.Error:
            return 0
        total = 0
        for m in menus_pos:
            menu, _ = Menu.objects.update_or_create(
                nombre=m["nombre"], defaults={"precio_especial": round(m["precio"]) or None, "activo": True})
            menu.items.all().delete()
            for c in (c for c in comp if c["menu"] == m["codigo"]):
                p = Producto.objects.filter(codigo=c["item"]).first()
                if p is None:
                    continue
                var = bool(c["variante"]) and bool(p.var_nombre and p.var_precio)
                MenuItem.objects.update_or_create(menu=menu, producto=p, variante=var,
                                                  defaults={"cantidad": c["cantidad"]})
            total += 1
        return total
