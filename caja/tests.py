import json
import os
import sqlite3
import tempfile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from .boleta import calcular_totales, fmt, texto_boleta
from .models import Categoria, Config, Producto, Venta


class TotalesTests(TestCase):
    def test_iva_incluido_19(self):
        self.assertEqual(calcular_totales(11900, 19), (10000, 1900, 11900))

    def test_total_siempre_cuadra(self):
        for total in (1, 999, 3500, 4500, 123457):
            neto, iva, t = calcular_totales(total, 19)
            self.assertEqual(neto + iva, t)

    def test_sin_iva(self):
        self.assertEqual(calcular_totales(3500, 0), (3500, 0, 3500))

    def test_formato_chileno(self):
        self.assertEqual(fmt(1500), "1.500")
        self.assertEqual(fmt(1234567), "1.234.567")


class VentaTests(TestCase):
    def setUp(self):
        User.objects.create_user("caja", password="x")
        self.client.login(username="caja", password="x")
        cat = Categoria.objects.create(nombre="Menú")
        self.arroz = Producto.objects.create(codigo="004", nombre="Arroz chaufa", precio=4500, categoria=cat,
                                             var_nombre="solo porción", var_precio=3000)
        self.te = Producto.objects.create(codigo="006", nombre="Té", precio=1000)

    def post(self, items, nota=""):
        return self.client.post("/venta/crear/", json.dumps({"items": items, "nota": nota}),
                                content_type="application/json")

    def test_requiere_login(self):
        self.client.logout()
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.post("/venta/crear/", "{}", content_type="application/json").status_code, 302)

    def test_crea_venta_y_boleta(self):
        r = self.post([{"id": self.arroz.id, "cantidad": 2}, {"id": self.te.id, "variante": False, "cantidad": 1}],
                      nota="Mesa 3")
        self.assertEqual(r.status_code, 200)
        v = Venta.objects.get()
        self.assertEqual(v.total, 10000)
        self.assertEqual(v.neto + v.iva, v.total)
        texto = texto_boleta(v, Config.actual())
        self.assertIn("Boleta #%d" % v.pk, texto)
        self.assertIn("Mesa 3", texto)
        self.assertIn("TOTAL", texto)
        self.assertIn("$10.000", texto)
        self.assertEqual(self.client.get(r.json()["url"]).status_code, 200)

    def test_variante_usa_su_precio(self):
        self.post([{"id": self.arroz.id, "variante": True, "cantidad": 1}])
        v = Venta.objects.get()
        self.assertEqual(v.total, 3000)
        self.assertIn("solo porción", v.detalles.get().nombre)

    def test_el_precio_del_navegador_se_ignora(self):
        self.post([{"id": self.te.id, "cantidad": 1, "precio": 1}])
        self.assertEqual(Venta.objects.get().total, 1000)

    def test_pedido_invalido(self):
        self.assertEqual(self.post([]).status_code, 400)
        self.assertEqual(self.post([{"id": self.te.id, "cantidad": 0}]).status_code, 400)
        self.assertEqual(self.post([{"id": 9999, "cantidad": 1}]).status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)

    def test_boleta_58mm_no_pasa_de_32_columnas(self):
        c = Config.actual(); c.papel = "58"; c.save()
        self.post([{"id": self.arroz.id, "cantidad": 1}])
        for linea in texto_boleta(Venta.objects.get(), c).splitlines():
            self.assertLessEqual(len(linea), 32, linea)

    def test_imprimir_usb_sin_configurar_avisa(self):
        self.post([{"id": self.te.id, "cantidad": 1}])
        r = self.client.post(f"/boleta/{Venta.objects.get().pk}/imprimir/", follow=True)
        self.assertContains(r, "no está configurada")


class PanelTests(TestCase):
    def setUp(self):
        User.objects.create_user("caja", password="x")
        self.client.login(username="caja", password="x")

    def test_panel_vacio(self):
        r = self.client.get("/")
        self.assertContains(r, "Todavía no se ha registrado ninguna venta")
        self.assertEqual(r.context["n"], 0)

    def test_panel_con_ventas_reales(self):
        te = Producto.objects.create(codigo="006", nombre="Té", precio=1000)
        arroz = Producto.objects.create(codigo="004", nombre="Arroz", precio=4500)
        for items in ([{"id": te.id, "cantidad": 3}], [{"id": arroz.id, "cantidad": 1}, {"id": te.id, "cantidad": 1}]):
            self.client.post("/venta/crear/", json.dumps({"items": items}), content_type="application/json")
        r = self.client.get("/")
        self.assertEqual((r.context["n"], r.context["total"], r.context["promedio"]), (2, 8500, 4250))
        self.assertEqual([(p["nombre"], p["c"]) for p in r.context["top"]], [("Té", 4), ("Arroz", 1)])
        self.assertEqual(r.context["semana"][-1]["total"], 8500)
        self.assertContains(r, "$8.500")        # formato chileno con punto de miles
        self.assertContains(r, "$4.250")

    def test_navegacion_lateral_y_paginas(self):
        r = self.client.get("/venta/")
        for texto in ("Panel principal", "Nueva venta", "Boletas e historial"):
            self.assertContains(r, texto)
        self.assertNotContains(r, "Administración avanzada")   # solo para administradores
        self.assertEqual(self.client.get("/historial/").status_code, 200)

    def test_admin_ve_enlace_avanzado(self):
        User.objects.create_superuser("jefe", password="x")
        self.client.login(username="jefe", password="x")
        self.assertContains(self.client.get("/"), "Administración avanzada")


class ProductosCategoriasTests(TestCase):
    def setUp(self):
        User.objects.create_user("mozo", password="x")
        User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")
        self.menu = Categoria.objects.create(nombre="Menú")
        self.arroz = Producto.objects.create(codigo="001", nombre="Arroz chaufa", precio=4500, categoria=self.menu)

    def guardar(self, **extra):
        datos = {"nombre": "Wantán frito", "precio": "2000", "categoria": "", "codigo": "", "activo": "on"}
        datos.update(extra)
        return self.client.post("/productos/nuevo/", datos)

    # --- acceso
    def test_solo_administrador(self):
        self.client.login(username="mozo", password="x")
        for url in ("/productos/", "/categorias/", "/productos/nuevo/", "/categorias/nueva/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(f"/productos/{self.arroz.pk}/eliminar/").status_code, 403)
        self.assertNotContains(self.client.get("/venta/"), "href=\"/productos/\"")
        self.client.logout()
        self.assertEqual(self.client.get("/productos/").status_code, 302)

    # --- crear / editar
    def test_crear_producto_con_codigo_automatico(self):
        r = self.guardar(descripcion="  Crujiente ")
        self.assertEqual(r.json(), {"ok": True})
        p = Producto.objects.get(nombre="Wantán frito")
        self.assertEqual((p.codigo, p.precio, p.descripcion), ("002", 2000, "Crujiente"))

    def test_validaciones_del_servidor(self):
        for malo in ({"precio": "0"}, {"precio": "-5"}, {"precio": "abc"}, {"precio": "99999999"},
                     {"nombre": "   "}, {"codigo": "001"},
                     {"var_nombre": "porción"}, {"var_precio": "1000"}):
            self.assertEqual(self.guardar(**malo).status_code, 422, malo)
        self.assertEqual(Producto.objects.count(), 1)

    def test_editar_producto_y_precio_no_cambia_ventas_viejas(self):
        self.client.post("/venta/crear/", json.dumps({"items": [{"id": self.arroz.id, "cantidad": 2}]}),
                         content_type="application/json")
        r = self.client.post(f"/productos/{self.arroz.pk}/editar/",
                             {"nombre": "Arroz chaufa especial", "precio": "5000", "categoria": self.menu.pk,
                              "codigo": "001", "activo": "on"})
        self.assertEqual(r.json(), {"ok": True})
        d = Venta.objects.get().detalles.get()
        self.assertEqual((d.nombre, d.precio, Venta.objects.get().total), ("Arroz chaufa", 4500, 9000))
        self.assertEqual(Producto.objects.get(pk=self.arroz.pk).precio, 5000)

    # --- búsqueda y filtros
    def test_busqueda_y_filtros(self):
        Producto.objects.create(codigo="002", nombre="Té", precio=1000)
        Producto.objects.create(codigo="003", nombre="Wantán", precio=2000, categoria=self.menu, activo=False)
        nombres = lambda qs: sorted(p.nombre for p in self.client.get("/productos/" + qs).context["productos"])
        self.assertEqual(nombres(""), ["Arroz chaufa", "Té"])                      # solo activos por defecto
        self.assertEqual(nombres("?q=arroz"), ["Arroz chaufa"])
        self.assertEqual(nombres("?q=002"), ["Té"])
        self.assertEqual(nombres(f"?categoria={self.menu.pk}&estado=todos"), ["Arroz chaufa", "Wantán"])
        self.assertEqual(nombres("?categoria=sin"), ["Té"])
        self.assertEqual(nombres("?estado=inactivos"), ["Wantán"])

    # --- desactivar / eliminar
    def test_producto_desactivado_no_se_vende(self):
        self.client.post(f"/productos/{self.arroz.pk}/estado/")
        self.arroz.refresh_from_db()
        self.assertFalse(self.arroz.activo)
        self.assertEqual(len(self.client.get("/venta/").context["productos"]), 0)
        r = self.client.post("/venta/crear/", json.dumps({"items": [{"id": self.arroz.id, "cantidad": 1}]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)
        self.client.post(f"/productos/{self.arroz.pk}/estado/")           # se puede volver a activar
        self.arroz.refresh_from_db()
        self.assertTrue(self.arroz.activo)

    def test_eliminar_producto_conserva_ventas(self):
        self.client.post("/venta/crear/", json.dumps({"items": [{"id": self.arroz.id, "cantidad": 1}]}),
                         content_type="application/json")
        self.client.post(f"/productos/{self.arroz.pk}/eliminar/")
        self.assertFalse(Producto.objects.exists())
        self.assertEqual(Venta.objects.get().detalles.get().nombre, "Arroz chaufa")

    def test_next_externo_se_ignora(self):
        r = self.client.post(f"/productos/{self.arroz.pk}/estado/", {"next": "https://malo.example/"})
        self.assertEqual(r["Location"], "/productos/")

    # --- categorías
    def test_categorias_crud(self):
        self.assertEqual(self.client.post("/categorias/nueva/", {"nombre": " Bebidas "}).json(), {"ok": True})
        self.assertTrue(Categoria.objects.filter(nombre="Bebidas").exists())
        self.assertEqual(self.client.post("/categorias/nueva/", {"nombre": "bebidas"}).status_code, 422)  # repetida
        c = Categoria.objects.get(nombre="Bebidas")
        self.assertEqual(self.client.post(f"/categorias/{c.pk}/editar/", {"nombre": "Bebidas frías"}).json(), {"ok": True})
        c.refresh_from_db()
        self.assertEqual(c.nombre, "Bebidas frías")

    def test_categoria_con_productos_no_se_elimina(self):
        self.client.post(f"/categorias/{self.menu.pk}/eliminar/")
        self.assertTrue(Categoria.objects.filter(pk=self.menu.pk).exists())
        vacia = Categoria.objects.create(nombre="Vacía")
        self.client.post(f"/categorias/{vacia.pk}/eliminar/")
        self.assertFalse(Categoria.objects.filter(pk=vacia.pk).exists())

    def test_categoria_se_refleja_en_pantalla_de_ventas(self):
        self.assertEqual(self.client.get("/venta/").context["categorias"], ["Menú"])
        self.client.post(f"/categorias/{self.menu.pk}/editar/", {"nombre": "Platos de fondo"})
        self.assertEqual(self.client.get("/venta/").context["categorias"], ["Platos de fondo"])
        p = Producto.objects.get(pk=self.arroz.pk)
        self.client.post(f"/productos/{p.pk}/editar/", {"nombre": p.nombre, "precio": p.precio, "categoria": "", "codigo": p.codigo, "activo": "on"})
        self.assertEqual(self.client.get("/venta/").context["categorias"], ["Otros"])


class ImportarTests(TestCase):
    def test_importa_desde_pos_db(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "pos.db")
            c = sqlite3.connect(ruta)
            c.execute("CREATE TABLE productos (codigo TEXT, nombre TEXT, precio REAL, categoria TEXT, "
                      "var_nombre TEXT, var_precio REAL, es_menu INTEGER)")
            c.execute("CREATE TABLE config (clave TEXT, valor TEXT)")
            c.executemany("INSERT INTO productos VALUES (?,?,?,?,?,?,?)", [
                ("001", "Arroz", 4500.0, "Menú", "porción", 3000.0, 0),
                ("M1", "Menú combo", 9000.0, "Menú", "", None, 1)])
            c.execute("INSERT INTO config VALUES ('nombre_negocio','Dragón Rojo')")
            c.execute("INSERT INTO config VALUES ('impuesto','19')")
            c.commit(); c.close()
            call_command("importar_pos_db", ruta, verbosity=0)
        p = Producto.objects.get()
        self.assertEqual((p.codigo, p.precio, p.var_precio), ("001", 4500, 3000))
        self.assertEqual(Config.actual().nombre_negocio, "Dragón Rojo")
