import json
from datetime import timedelta
import os
import sqlite3
import tempfile
from django.conf import settings

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from . import reportes
from .boleta import calcular_totales, texto_boleta
from .forms import motivo_bloqueo
from .models import BloqueoLogin, Categoria, Cierre, Config, DetalleVenta, Menu, MenuItem, Producto, Venta


def _json(datos):
    """Cuerpo de una venta; cada cobro lleva su propio token, como hace el navegador."""
    return json.dumps({"token": __import__("uuid").uuid4().hex, **datos})


class TotalesTests(TestCase):
    def test_iva_incluido_19(self):
        self.assertEqual(calcular_totales(11900, 19), (10000, 1900, 11900))

    def test_total_siempre_cuadra(self):
        for total in (1, 999, 3500, 4500, 123457):
            neto, iva, t = calcular_totales(total, 19)
            self.assertEqual(neto + iva, t)

    def test_sin_iva(self):
        self.assertEqual(calcular_totales(3500, 0), (3500, 0, 3500))

    def test_formato_por_defecto_es_el_de_siempre(self):
        self.assertEqual(Config().dinero(1500), "$1.500")
        self.assertEqual(Config().dinero(1234567), "$1.234.567")


class VentaTests(TestCase):
    def setUp(self):
        User.objects.create_user("caja", password="x")
        self.client.login(username="caja", password="x")
        cat = Categoria.objects.create(nombre="Menú")
        self.arroz = Producto.objects.create(codigo="004", nombre="Arroz chaufa", precio=4500, categoria=cat,
                                             var_nombre="solo porción", var_precio=3000)
        self.te = Producto.objects.create(codigo="006", nombre="Té", precio=1000)

    def post(self, items, nota=""):
        return self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": items, "nota": nota}),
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
        self.assertIn("COMPROBANTE DE VENTA N° %d" % v.pk, texto)
        self.assertIn("Mesa 3", texto)
        self.assertIn("TOTAL PAGADO", texto)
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
        User.objects.create_user("caja", password="x", is_staff=True)
        self.client.login(username="caja", password="x")

    def test_panel_vacio(self):
        r = self.client.get("/panel/")
        self.assertContains(r, "Todavía no se ha registrado ninguna venta")
        self.assertEqual(r.context["n"], 0)

    def test_panel_con_ventas_reales(self):
        te = Producto.objects.create(codigo="006", nombre="Té", precio=1000)
        arroz = Producto.objects.create(codigo="004", nombre="Arroz", precio=4500)
        for items in ([{"id": te.id, "cantidad": 3}], [{"id": arroz.id, "cantidad": 1}, {"id": te.id, "cantidad": 1}]):
            self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": items}), content_type="application/json")
        r = self.client.get("/panel/")
        self.assertEqual((r.context["n"], r.context["total"], r.context["promedio"]), (2, 8500, 4250))
        self.assertEqual([(p["nombre"], p["c"]) for p in r.context["top"]], [("Té", 4), ("Arroz", 1)])
        self.assertEqual(r.context["semana"][-1]["total"], 8500)
        self.assertContains(r, "$8.500")        # formato chileno con punto de miles
        self.assertContains(r, "$4.250")

    def test_navegacion_completa_del_administrador(self):
        r = self.client.get("/venta/")
        for texto in ("Panel principal", "Nueva venta", "Boletas e historial", "Productos", "Categorías", "Menús y combos",
                      "Personal y usuarios", "Estadísticas y reportes", "Cierre de caja", "Configuración"):
            self.assertContains(r, texto)
        self.assertNotContains(r, "Administración avanzada")   # solo superusuario
        self.assertEqual(self.client.get("/historial/").status_code, 200)

    def test_trabajador_solo_ve_ventas_e_historial(self):
        User.objects.create_user("mozo", password="x")
        self.client.login(username="mozo", password="x")
        r = self.client.get("/venta/")
        for texto in ("Nueva venta", "Boletas e historial"):
            self.assertContains(r, texto)
        for ruta in ("/panel/", "/productos/", "/categorias/", "/menus/", "/usuarios/", "/estadisticas/", "/cierre/", "/configuracion/"):
            self.assertNotContains(r, f'href="{ruta}"')
        self.assertEqual(self.client.get("/panel/").status_code, 403)

    def test_superusuario_ve_enlace_avanzado(self):
        User.objects.create_superuser("jefe", password="x")
        self.client.login(username="jefe", password="x")
        self.assertContains(self.client.get("/panel/"), "Administración avanzada")

    def test_entrada_segun_rol(self):
        self.assertEqual(self.client.get("/")["Location"], "/panel/")
        User.objects.create_user("mozo", password="x")
        self.client.login(username="mozo", password="x")
        self.assertEqual(self.client.get("/")["Location"], "/venta/")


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
        self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 2}]}),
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
        r = self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 1}]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)
        self.client.post(f"/productos/{self.arroz.pk}/estado/")           # se puede volver a activar
        self.arroz.refresh_from_db()
        self.assertTrue(self.arroz.activo)

    def test_eliminar_producto_conserva_ventas(self):
        self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 1}]}),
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


class MenusTests(TestCase):
    def setUp(self):
        User.objects.create_user("mozo", password="x")
        User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")
        mk = lambda c, n, p, **kw: Producto.objects.create(codigo=c, nombre=n, precio=p, **kw)
        self.arroz, self.pollo = mk("1", "Arroz chaufa", 4000, var_nombre="porción", var_precio=3000), mk("2", "Pollo mongoliano", 6000)
        self.wantan, self.bebida = mk("3", "Wantán", 2000), mk("4", "Bebida", 1500)

    def crear(self, nombre="Menú familiar", filas=((1, 1), (2, 1), (3, 1), (4, 1)), **extra):
        datos = {"nombre": nombre, "activo": "on", "comp_producto": [], "comp_cantidad": []}
        for pid, cant in filas:
            datos["comp_producto"].append(str(pid)); datos["comp_cantidad"].append(str(cant))
        datos.update(extra)
        return self.client.post("/menus/nuevo/", datos)

    def vender(self, items):
        return self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": items}), content_type="application/json")

    # --- cálculo automático (ejemplos del encargo)
    def test_suma_de_componentes(self):
        self.assertEqual(self.crear().status_code, 302)
        a = Menu.objects.get().analisis
        self.assertEqual((a["normal"], a["final"], a["ahorro"]), (13500, 13500, 0))

    def test_precio_especial_y_ahorro(self):
        self.crear(filas=((1, 2), (2, 1), (4, 2)), precio_especial="15000")
        a = Menu.objects.get().analisis
        self.assertEqual((a["normal"], a["final"], a["ahorro"]), (17000, 15000, 2000))

    def test_variante_como_componente(self):
        self.crear(filas=[], comp_producto=["1:v", "4"], comp_cantidad=["2", "1"])
        self.assertEqual(Menu.objects.get().analisis["normal"], 2 * 3000 + 1500)

    def test_cambio_de_precio_se_refleja_en_el_menu(self):
        self.crear()
        self.pollo.precio = 7000; self.pollo.save()
        self.assertEqual(Menu.objects.get().analisis["normal"], 14500)

    def test_precio_invalido_no_muestra_total(self):
        self.crear()
        self.wantan.precio = 0; self.wantan.save()
        a = Menu.objects.get().analisis
        self.assertIsNone(a["normal"]); self.assertIsNone(a["final"]); self.assertFalse(a["vendible"])
        self.assertIn("no tiene un precio válido", " ".join(a["bloqueos"]))
        self.assertContains(self.client.get("/menus/"), "no tiene un precio válido")

    def test_componente_desactivado_bloquea_la_venta(self):
        self.crear()
        self.bebida.activo = False; self.bebida.save()
        self.assertFalse(Menu.objects.get().analisis["vendible"])
        self.assertEqual(len(self.client.get("/venta/").context["menus"]), 0)
        m = Menu.objects.get()
        self.assertEqual(self.vender([{"menu": m.id, "cantidad": 1}]).status_code, 400)

    # --- validaciones
    def test_validaciones_del_editor(self):
        for malo in ({"nombre": " "}, {"precio_especial": "99999999"}, {"precio_especial": "99999"},   # mayor que la suma
                     {"filas": []}, {"filas": ((1, 0),)}, {"filas": ((1, 100),)}, {"filas": ((999, 1),)}):
            self.assertEqual(self.crear(**malo).status_code, 422, malo)
        self.crear()
        self.assertEqual(self.crear().status_code, 422)          # nombre repetido
        self.assertEqual(Menu.objects.count(), 1)

    def test_filas_repetidas_se_suman(self):
        self.crear(filas=((4, 1), (4, 2)))
        self.assertEqual(Menu.objects.get().items.get().cantidad, 3)

    def test_solo_administrador(self):
        self.client.login(username="mozo", password="x")
        self.assertEqual(self.client.get("/menus/").status_code, 403)
        self.assertEqual(self.crear("Otro").status_code, 403)

    # --- editar, duplicar, activar, eliminar
    def test_editar_duplicar_activar_eliminar(self):
        self.crear()
        m = Menu.objects.get()
        self.client.post(f"/menus/{m.pk}/editar/", {"nombre": "Menú grande", "activo": "on",
                         "comp_producto": ["2"], "comp_cantidad": ["3"]})
        m.refresh_from_db()
        self.assertEqual((m.nombre, m.analisis["normal"]), ("Menú grande", 18000))
        self.client.post(f"/menus/{m.pk}/duplicar/")
        copia = Menu.objects.exclude(pk=m.pk).get()
        self.assertEqual((copia.nombre, copia.activo, copia.analisis["normal"]), ("Menú grande (copia)", False, 18000))
        self.client.post(f"/menus/{copia.pk}/estado/")
        copia.refresh_from_db(); self.assertTrue(copia.activo)
        self.client.post(f"/menus/{copia.pk}/eliminar/")
        self.assertEqual(Menu.objects.count(), 1)

    def test_producto_en_un_menu_no_se_elimina(self):
        self.crear()
        self.client.post(f"/productos/{self.arroz.pk}/eliminar/")
        self.assertTrue(Producto.objects.filter(pk=self.arroz.pk).exists())

    # --- venta de menús
    def test_venta_de_menu_guarda_contenido_y_precio_del_servidor(self):
        self.crear(filas=((1, 2), (2, 1), (4, 2)), precio_especial="15000")
        m = Menu.objects.get()
        r = self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"menu": m.id, "cantidad": 2, "precio": 1}]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        v = Venta.objects.get(); d = v.detalles.get()
        self.assertEqual((v.total, d.precio, d.cantidad, d.menu_id), (30000, 15000, 2, m.id))
        self.assertEqual(d.contenido_lineas(), ["4 x Arroz chaufa", "2 x Pollo mongoliano", "4 x Bebida"])
        self.assertIn("    - 4 x Arroz chaufa", texto_boleta(v, Config.actual()))

    def test_editar_menu_o_precios_no_cambia_ventas_viejas(self):
        self.crear(); m = Menu.objects.get()
        self.vender([{"menu": m.id, "cantidad": 1}])
        self.pollo.precio = 9000; self.pollo.save()
        self.client.post(f"/menus/{m.pk}/eliminar/")
        d = DetalleVenta.objects.get()
        self.assertEqual((d.nombre, d.precio, d.menu_id), ("Menú familiar", 13500, None))
        self.assertEqual(len(d.contenido), 4)

    def test_menu_y_productos_en_el_mismo_pedido(self):
        self.crear(); m = Menu.objects.get()
        self.vender([{"menu": m.id, "cantidad": 1}, {"id": self.bebida.id, "cantidad": 2}])
        self.assertEqual(Venta.objects.get().total, 13500 + 3000)
        self.assertEqual(self.client.get("/venta/").context["menus"][0]["precio"], 13500)

    def test_menu_desactivado_no_se_vende(self):
        self.crear(); m = Menu.objects.get()
        self.client.post(f"/menus/{m.pk}/estado/")
        self.assertEqual(self.vender([{"menu": m.id, "cantidad": 1}]).status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)


class VentasYComprobantesTests(TestCase):
    def setUp(self):
        User.objects.create_user("jefe", password="x", is_staff=True)      # los descuentos son del administrador
        self.client.login(username="jefe", password="x")
        self.arroz = Producto.objects.create(codigo="1", nombre="Arroz chaufa", precio=4000)
        self.te = Producto.objects.create(codigo="2", nombre="Té", precio=1000)

    def vender(self, items=None, **extra):
        datos = {"items": items or [{"id": self.arroz.id, "cantidad": 2}, {"id": self.te.id, "cantidad": 2}],
                 "metodo_pago": "efectivo"}                      # subtotal 10.000
        datos.update(extra)
        return self.client.post("/venta/crear/", _json(datos), content_type="application/json")

    # --- método de pago
    def test_metodo_de_pago_es_obligatorio_y_valido(self):
        for malo in (None, "", "bitcoin", 5):
            self.assertEqual(self.vender(metodo_pago=malo).status_code, 400, malo)
        self.assertEqual(Venta.objects.count(), 0)
        for m in ("efectivo", "debito", "credito", "transferencia"):
            self.assertEqual(self.vender(metodo_pago=m).status_code, 200)
        self.assertEqual(sorted(Venta.objects.values_list("metodo_pago", flat=True)),
                         ["credito", "debito", "efectivo", "transferencia"])

    # --- descuentos
    def test_descuento_en_porcentaje(self):
        self.vender(descuento={"tipo": "porcentaje", "valor": 10})
        v = Venta.objects.get()
        self.assertEqual((v.descuento, v.total, v.subtotal_bruto), (1000, 9000, 10000))
        self.assertEqual((v.neto, v.iva), calcular_totales(9000, 19)[:2])      # el IVA se calcula sobre lo pagado

    def test_descuento_en_monto(self):
        self.vender(descuento={"tipo": "monto", "valor": 2500})
        self.assertEqual(Venta.objects.get().total, 7500)

    def test_descuento_redondea_igual_que_el_navegador(self):
        self.vender([{"id": self.te.id, "cantidad": 1}], descuento={"tipo": "porcentaje", "valor": 15})   # 150 exacto
        self.assertEqual(Venta.objects.get().descuento, 150)
        Producto.objects.create(codigo="3", nombre="Raro", precio=1001)
        self.vender([{"id": Producto.objects.get(codigo="3").id, "cantidad": 1}], descuento={"tipo": "porcentaje", "valor": 50})
        self.assertEqual(Venta.objects.latest("id").descuento, 501)           # 500,5 sube

    def test_descuentos_invalidos_se_rechazan(self):
        for malo in ({"tipo": "monto", "valor": 10000}, {"tipo": "monto", "valor": 99999}, {"tipo": "porcentaje", "valor": 100},
                     {"tipo": "porcentaje", "valor": 101}, {"tipo": "monto", "valor": -5}, {"tipo": "raro", "valor": 5},
                     {"tipo": "monto", "valor": "abc"}, "10%"):
            self.assertEqual(self.vender(descuento=malo).status_code, 400, malo)
        self.assertEqual(Venta.objects.count(), 0)
        self.assertEqual(self.vender(descuento={"tipo": "monto", "valor": 0}).status_code, 200)   # 0 = sin descuento

    # --- comprobante
    def test_comprobante_interno_completo(self):
        c = Config.actual(); c.nombre_negocio = "Dragón Rojo"; c.direccion = "Av. Siempre Viva 123"; c.telefono = "+56 9 1111 2222"; c.save()
        self.vender(descuento={"tipo": "monto", "valor": 1000}, nota="Mesa 4", metodo_pago="transferencia")
        t = texto_boleta(Venta.objects.get(), c)
        for esperado in ("Dragón Rojo", "Av. Siempre Viva 123", "Tel: +56 9 1111 2222", "COMPROBANTE DE VENTA N° 1", "Mesa 4",
                         "Arroz chaufa", "2 x $4.000", "$8.000", "Subtotal", "$10.000", "Descuento", "-$1.000",
                         "IVA 19% incluido", "TOTAL PAGADO", "$9.000", "Pago: Transferencia", "No es boleta tributaria"):
            self.assertIn(esperado, t)
        self.assertNotIn("Boleta #", t)

    def test_comprobante_sin_descuento_ni_lineas_vacias(self):
        self.vender()
        t = texto_boleta(Venta.objects.get(), Config.actual())
        self.assertNotIn("Descuento", t); self.assertNotIn("Subtotal", t)

    def test_detalle_de_venta_y_reimpresion(self):
        self.vender(descuento={"tipo": "porcentaje", "valor": 10}, nota="Para llevar")
        r = self.client.get("/boleta/1/")
        for esperado in ("Venta N° 1", "Arroz chaufa", "Total pagado", "$9.000", "Efectivo", "Para llevar", "Subtotal"):
            self.assertContains(r, esperado)
        self.assertContains(self.client.post("/boleta/1/imprimir/", follow=True), "no está configurada")
        self.assertEqual(self.client.get("/boleta/999/").status_code, 404)

    # --- historial
    def test_historial_buscar_por_folio_y_fechas(self):
        for _ in range(3):
            self.vender()
        viejo = Venta.objects.get(pk=1)
        Venta.objects.filter(pk=1).update(fecha=viejo.fecha - timedelta(days=10))
        hoy = lambda q="": self.client.get("/historial/" + q).context
        self.assertEqual(hoy()["n"], 2)                                         # por defecto: hoy
        self.assertEqual(hoy("?folio=1")["n"], 1)                               # el folio ignora las fechas
        self.assertEqual(hoy("?folio=%231")["n"], 1)
        self.assertEqual(hoy("?folio=99")["n"], 0)
        desde = (timezone.localdate() - timedelta(days=11)).isoformat()
        self.assertEqual(hoy(f"?desde={desde}")["n"], 3)
        self.assertEqual(hoy(f"?desde={timezone.localdate()}&hasta={desde}")["n"], 3)     # rango invertido se corrige
        self.assertEqual(hoy("?folio=abc")["n"], 2)                             # folio no numérico: se ignora

    def test_historial_totales_pago_y_ventas_antiguas(self):
        self.vender(descuento={"tipo": "monto", "valor": 1000}, metodo_pago="debito")
        antigua = Venta.objects.create(total=5000, neto=4202, iva=798)          # anterior a registrar el pago
        r = self.client.get("/historial/")
        self.assertEqual((r.context["n"], r.context["total"], r.context["descuentos"]), (2, 14000, 1000))
        self.assertContains(r, "Tarjeta de débito"); self.assertContains(r, "Sin registrar")
        self.assertEqual(antigua.metodo_nombre, "Sin registrar")
        self.assertContains(self.client.get(f"/boleta/{antigua.pk}/"), "Sin registrar")

    def test_historial_pagina(self):
        for _ in range(30):
            self.vender([{"id": self.te.id, "cantidad": 1}])
        r = self.client.get("/historial/")
        self.assertEqual((len(r.context["pagina"]), r.context["pagina"].paginator.num_pages), (25, 2))
        self.assertEqual(len(self.client.get("/historial/?pagina=2").context["pagina"]), 5)
        self.assertContains(r, "Siguiente")

    def test_pantalla_de_venta_trae_busqueda_y_pagos(self):
        r = self.client.get("/venta/")
        for esperado in ('id="buscar"', 'data-metodo="efectivo"', 'data-metodo="credito"', 'id="desc-valor"'):
            self.assertContains(r, esperado)


class UsuariosTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_user("jefe", password="Clave-Segura-1", is_staff=True)
        self.mozo = User.objects.create_user("mozo", password="Clave-Segura-1", first_name="Mozo")
        self.client.login(username="jefe", password="Clave-Segura-1")

    def datos(self, **extra):
        d = {"username": "ana", "first_name": "Ana", "rol": "trabajador", "password1": "Cocina-Wok-77",
             "password2": "Cocina-Wok-77", "is_active": "on"}
        d.update(extra)
        return d

    def test_solo_administrador(self):
        self.client.login(username="mozo", password="Clave-Segura-1")
        for url in ("/usuarios/", "/usuarios/nuevo/", f"/usuarios/{self.jefe.pk}/editar/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(f"/usuarios/{self.jefe.pk}/estado/").status_code, 403)

    def test_crear_trabajador_y_administrador(self):
        self.assertEqual(self.client.post("/usuarios/nuevo/", self.datos()).json(), {"ok": True})
        ana = User.objects.get(username="ana")
        self.assertFalse(ana.is_staff); self.assertTrue(ana.check_password("Cocina-Wok-77"))
        self.assertNotEqual(ana.password, "Cocina-Wok-77")                      # guardada con hash
        self.client.post("/usuarios/nuevo/", self.datos(username="beto", rol="administrador"))
        self.assertTrue(User.objects.get(username="beto").is_staff)
        self.client.logout()
        self.assertTrue(self.client.login(username="ana", password="Cocina-Wok-77"))

    def test_validaciones(self):
        for malo in ({"password1": "", "password2": ""}, {"password2": "otra"}, {"password1": "abc", "password2": "abc"},
                     {"password1": "12345678", "password2": "12345678"}, {"username": "con espacio"}, {"username": "JEFE"},
                     {"first_name": ""}, {"rol": "dios"}):
            self.assertEqual(self.client.post("/usuarios/nuevo/", self.datos(**malo)).status_code, 422, malo)
        self.assertEqual(User.objects.count(), 2)

    def test_editar_rol_nombre_y_contrasena_opcional(self):
        d = self.datos(username="mozo", first_name="Mozo Nuevo", rol="administrador", password1="", password2="")
        self.assertEqual(self.client.post(f"/usuarios/{self.mozo.pk}/editar/", d).json(), {"ok": True})
        self.mozo.refresh_from_db()
        self.assertTrue(self.mozo.is_staff); self.assertEqual(self.mozo.first_name, "Mozo Nuevo")
        self.assertTrue(self.mozo.check_password("Clave-Segura-1"))              # vacía = no cambia
        self.client.post(f"/usuarios/{self.mozo.pk}/editar/", self.datos(username="mozo", password1="Otra-Clave-55", password2="Otra-Clave-55"))
        self.mozo.refresh_from_db(); self.assertTrue(self.mozo.check_password("Otra-Clave-55"))
        self.assertFalse(self.mozo.is_staff)

    def test_desactivar_y_activar(self):
        self.client.post(f"/usuarios/{self.mozo.pk}/estado/")
        self.mozo.refresh_from_db(); self.assertFalse(self.mozo.is_active)
        self.client.logout()
        self.assertFalse(self.client.login(username="mozo", password="Clave-Segura-1"))
        self.client.login(username="jefe", password="Clave-Segura-1")
        self.client.post(f"/usuarios/{self.mozo.pk}/estado/")
        self.mozo.refresh_from_db(); self.assertTrue(self.mozo.is_active)

    def test_no_puede_bloquearse_a_si_mismo(self):
        self.client.post(f"/usuarios/{self.jefe.pk}/estado/")
        self.jefe.refresh_from_db(); self.assertTrue(self.jefe.is_active)
        r = self.client.post(f"/usuarios/{self.jefe.pk}/editar/", self.datos(username="jefe", rol="trabajador", password1="", password2=""))
        self.assertEqual(r.status_code, 422)
        self.jefe.refresh_from_db(); self.assertTrue(self.jefe.is_staff)

    def test_siempre_queda_un_administrador_activo(self):
        otro = User.objects.create_user("otro", password="x", is_staff=True)
        self.client.post(f"/usuarios/{otro.pk}/estado/")                       # hay otro administrador: se puede
        otro.refresh_from_db(); self.assertFalse(otro.is_active)
        self.assertIn("al menos un administrador", motivo_bloqueo(self.jefe, self.mozo, True))   # el único activo
        self.assertIsNone(motivo_bloqueo(self.mozo, self.jefe, False))

    def test_superusuario_no_pasa_a_trabajador(self):
        root = User.objects.create_superuser("root", password="Clave-Segura-1")
        r = self.client.post(f"/usuarios/{root.pk}/editar/", self.datos(username="root", rol="trabajador", password1="", password2=""))
        self.assertEqual(r.status_code, 422)


class ConfiguracionTests(TestCase):
    def setUp(self):
        User.objects.create_user("mozo", password="x")
        User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")

    def datos(self, **extra):
        d = {"nombre_negocio": "Dragón Rojo", "nombre_jefe": "Sr. Li", "rut": "76.123.456-7", "direccion": "Av. 123",
             "telefono": "+56 9 1111 2222", "contacto": "hola@dragonrojo.cl", "mensaje_final": "¡Vuelva pronto!",
             "iva_pct": "19", "papel": "58", "imp_vid": "04B8", "imp_pid": "0e15", "id_fiscal_etiqueta": "RUT",
             "moneda_simbolo": "$", "moneda_antes": "on", "separador_miles": ".", "impuesto_nombre": "IVA",
             "impuesto_incluido": "on"}
        d.update(extra)
        return d

    def test_solo_administrador(self):
        self.client.login(username="mozo", password="x")
        self.assertEqual(self.client.get("/configuracion/").status_code, 403)
        self.assertEqual(self.client.post("/configuracion/", self.datos()).status_code, 403)

    def test_guardar_y_usar_en_el_comprobante(self):
        self.assertEqual(self.client.post("/configuracion/", self.datos()).status_code, 302)
        c = Config.actual()
        self.assertEqual((c.nombre_negocio, c.papel, c.imp_vid, c.imp_pid), ("Dragón Rojo", "58", "04b8", "0e15"))
        p = Producto.objects.create(codigo="1", nombre="Té", precio=1000)
        self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": p.id, "cantidad": 1}]}),
                         content_type="application/json")
        t = texto_boleta(Venta.objects.get(), Config.actual())
        for esperado in ("Dragón Rojo", "Sr. Li", "RUT: 76.123.456-7", "Av. 123", "Tel: +56 9 1111 2222", "hola@dragonrojo.cl", "¡Vuelva pronto!"):
            self.assertIn(esperado, t)
        self.assertTrue(all(len(l) <= 32 for l in t.splitlines()))
        self.assertContains(self.client.get("/boleta/1/"), "Imprimir en impresora USB")   # ya hay impresora configurada

    def test_validaciones(self):
        for malo in ({"iva_pct": "150"}, {"iva_pct": "-1"}, {"iva_pct": "abc"}, {"imp_vid": "zz"}, {"imp_pid": ""},
                     {"nombre_negocio": "   "}, {"papel": "100"}, {"moneda_simbolo": "  "}, {"moneda_simbolo": "ABCDEFG"},
                     {"separador_miles": "x"}):
            self.assertEqual(self.client.post("/configuracion/", self.datos(**malo)).status_code, 422, malo)
        self.assertEqual(Config.actual().nombre_negocio, "Mi negocio")

    def test_moneda_e_impuesto_se_guardan_y_formatean(self):
        self.client.post("/configuracion/", self.datos(moneda_simbolo="S/", moneda_antes="", separador_miles=",",
                                                        impuesto_nombre="IGV", iva_pct="18", id_fiscal_etiqueta="RUC"))
        c = Config.actual()
        self.assertEqual((c.moneda_simbolo, c.moneda_antes, c.separador_miles, c.impuesto_nombre, c.id_fiscal_etiqueta),
                         ("S/", False, ",", "IGV", "RUC"))
        self.assertEqual(c.dinero(1234567), "1,234,567S/")
        for simbolo, antes, sep, esperado in (("$", True, ".", "$1.500"), ("€", False, " ", "1 500€"),
                                              ("US$", True, "", "US$1500"), ("$", True, ",", "$1,500")):
            self.assertEqual(Config(moneda_simbolo=simbolo, moneda_antes=antes, separador_miles=sep).dinero(1500), esperado)
        self.assertEqual(Config().dinero(2000, "-"), "-$2.000")
        self.assertEqual(Config().dinero(0), "$0")

    def test_negocio_no_chileno_comprobante_y_pantallas(self):
        """Moneda, etiqueta fiscal y nombre se aplican al comprobante y a las pantallas (nada queda fijo en pesos/RUT)."""
        self.client.post("/configuracion/", self.datos(nombre_negocio="Café Sol", moneda_simbolo="S/", moneda_antes="",
                                                        separador_miles=" ", id_fiscal_etiqueta="RUC", rut="20123456789"))
        p = Producto.objects.create(codigo="1", nombre="Café", precio=12500)
        self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": p.id, "cantidad": 1}]}),
                         content_type="application/json")
        t = texto_boleta(Venta.objects.get(), Config.actual())
        self.assertIn("RUC: 20123456789", t)
        self.assertIn("12 500S/", t)
        self.assertNotIn("$", t)
        self.assertNotIn("RUT", t)
        r = self.client.get("/venta/")
        self.assertContains(r, '"simbolo": "S/"')
        self.assertContains(r, '"antes": false')
        self.assertContains(r, "Café Sol")
        self.assertContains(self.client.get("/boleta/1/"), "12 500S/")
        self.assertContains(self.client.get("/historial/"), "12 500S/")
        self.client.logout()
        login = self.client.get("/login/")
        self.assertContains(login, "Café Sol")
        for fijo in ("Comida China", "中"):
            self.assertNotContains(login, fijo)
            self.assertNotContains(r, fijo)

    def test_valores_por_defecto_son_los_de_siempre(self):
        c = Config.actual()
        self.assertEqual((c.moneda_simbolo, c.moneda_antes, c.separador_miles, c.impuesto_nombre, c.impuesto_incluido,
                          c.id_fiscal_etiqueta), ("$", True, ".", "IVA", True, "ID fiscal"))


class EstadisticasTests(TestCase):
    def setUp(self):
        User.objects.create_user("mozo", password="x")
        User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")
        self.arroz = Producto.objects.create(codigo="1", nombre="Arroz", precio=4000)
        self.te = Producto.objects.create(codigo="2", nombre="Té", precio=1000)
        self.menu = Menu.objects.create(nombre="Combo", precio_especial=5000)
        MenuItem.objects.create(menu=self.menu, producto=self.arroz, cantidad=1)
        MenuItem.objects.create(menu=self.menu, producto=self.te, cantidad=1)
        self.hoy = timezone.localdate()

    def vender(self, items, dias_atras=0, metodo="efectivo", **extra):
        r = self.client.post("/venta/crear/", _json({"items": items, "metodo_pago": metodo, **extra}),
                             content_type="application/json")
        v = Venta.objects.latest("id")
        Venta.objects.filter(pk=v.pk).update(fecha=timezone.now() - timedelta(days=dias_atras))
        return v

    def datos(self):
        self.vender([{"id": self.arroz.id, "cantidad": 2}])                                    # 8.000 hoy, efectivo
        self.vender([{"menu": self.menu.id, "cantidad": 1}, {"id": self.te.id, "cantidad": 1}], 0, "debito")   # 6.000 hoy
        self.vender([{"id": self.te.id, "cantidad": 3}], 2, "credito", descuento={"tipo": "monto", "valor": 500})  # 2.500, hace 2 días

    def test_solo_administrador(self):
        self.client.login(username="mozo", password="x")
        self.assertEqual(self.client.get("/estadisticas/").status_code, 403)

    def test_resumen_y_metodos_salen_de_las_ventas_reales(self):
        self.datos()
        r = self.client.get("/estadisticas/")
        self.assertEqual(r.context["resumen"], {"n": 3, "total": 16500, "descuentos": 500, "promedio": 5500})
        metodos = {m["clave"]: (m["n"], m["total"]) for m in r.context["metodos"]}
        self.assertEqual(metodos, {"efectivo": (1, 8000), "transferencia": (0, 0), "debito": (1, 6000), "credito": (1, 2500)})
        self.assertContains(r, "$16.500")

    def test_ranking_separa_productos_y_menus(self):
        self.datos()
        r = self.client.get("/estadisticas/")
        self.assertEqual([(p["nombre"], p["c"]) for p in r.context["productos"]], [("Té", 4), ("Arroz", 2)])
        self.assertEqual([(p["nombre"], p["c"]) for p in r.context["menus"]], [("Combo", 1)])

    def test_serie_por_dia_con_ceros_y_acumulado(self):
        self.datos()
        s = self.client.get("/estadisticas/?agrupar=dia").context["serie"]
        self.assertEqual(len(s), 30)                                                           # 30 días por defecto
        self.assertEqual([(f["total"], f["acumulado"]) for f in s[-3:]], [(2500, 2500), (0, 2500), (14000, 16500)])
        self.assertEqual(sum(f["total"] for f in s), 16500)

    def test_agrupar_por_semana_y_mes_conserva_el_total(self):
        self.datos()
        for agr in ("semana", "mes"):
            s = self.client.get(f"/estadisticas/?agrupar={agr}").context["serie"]
            self.assertEqual(sum(f["total"] for f in s), 16500, agr)
            self.assertEqual(sum(f["n"] for f in s), 3, agr)
            self.assertEqual(s[-1]["acumulado"], 16500)

    def test_filtros_de_fecha_y_valores_invalidos(self):
        self.datos()
        antes = self.client.get(f"/estadisticas/?desde={self.hoy - timedelta(days=1)}&hasta={self.hoy}").context["resumen"]
        self.assertEqual((antes["n"], antes["total"]), (2, 14000))                             # sin la de hace 2 días
        invertido = self.client.get(f"/estadisticas/?desde={self.hoy}&hasta={self.hoy - timedelta(days=5)}").context["resumen"]
        self.assertEqual(invertido["n"], 3)                                                    # rango invertido se corrige
        r = self.client.get("/estadisticas/?desde=basura&hasta=&agrupar=hacker")
        self.assertEqual((r.status_code, r.context["agrupar"]), (200, "dia"))

    def test_periodo_sin_ventas(self):
        self.assertContains(self.client.get("/estadisticas/"), "No hay ventas entre")


class CierreTests(TestCase):
    def setUp(self):
        User.objects.create_user("mozo", password="x")
        self.jefe = User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")
        self.te = Producto.objects.create(codigo="2", nombre="Té", precio=1000)

    def vender(self, n=1, metodo="efectivo"):
        self.client.post("/venta/crear/", _json({"metodo_pago": metodo, "items": [{"id": self.te.id, "cantidad": n}]}),
                         content_type="application/json")

    def cerrar(self, **extra):
        return self.client.post("/cierre/cerrar/", {"fondo_inicial": "", "efectivo_contado": "", "nota": "", **extra})

    def test_solo_administrador(self):
        self.vender()
        self.client.login(username="mozo", password="x")
        self.assertEqual(self.client.get("/cierre/").status_code, 403)
        self.assertEqual(self.cerrar().status_code, 403)
        self.assertFalse(Cierre.objects.exists())

    def test_resumen_del_periodo_abierto(self):
        self.vender(2); self.vender(1, "debito"); self.vender(3, "transferencia")
        c = self.client.get("/cierre/").context
        self.assertEqual((c["resumen"]["n"], c["resumen"]["total"], c["efectivo"]), (3, 6000, 2000))
        self.assertEqual({m["clave"]: m["total"] for m in c["metodos"]}, {"efectivo": 2000, "transferencia": 3000, "debito": 1000, "credito": 0})

    def test_cerrar_caja_guarda_foto_y_cierra_las_ventas(self):
        self.vender(2); self.vender(1, "debito")
        r = self.cerrar(fondo_inicial="10000", efectivo_contado="11500", nota="Turno noche")
        c = Cierre.objects.get()
        self.assertEqual(r["Location"], f"/cierre/{c.pk}/")
        self.assertEqual((c.n_ventas, c.total, c.fondo_inicial, c.efectivo_esperado, c.efectivo_contado, c.diferencia),
                         (2, 3000, 10000, 12000, 11500, -500))
        self.assertEqual((c.usuario, c.nota), (self.jefe, "Turno noche"))
        self.assertEqual(Venta.objects.filter(cierre=c).count(), 2)
        self.assertEqual({m["clave"]: m["total"] for m in c.por_metodo}["debito"], 1000)
        self.assertContains(self.client.get(f"/cierre/{c.pk}/"), "Faltan")

    def test_no_se_cierra_dos_veces_y_el_periodo_siguiente_es_nuevo(self):
        self.vender()
        self.cerrar()
        self.assertEqual(self.client.get("/cierre/").context["resumen"]["n"], 0)
        self.assertContains(self.client.post("/cierre/cerrar/", {}, follow=True), "No hay ventas por cerrar")
        self.assertEqual(Cierre.objects.count(), 1)
        self.vender(5)
        self.assertEqual(self.client.get("/cierre/").context["resumen"]["total"], 5000)
        self.cerrar()
        primero, segundo = Cierre.objects.order_by("id")
        self.assertEqual((primero.total, segundo.total), (1000, 5000))

    def test_montos_invalidos_no_cierran(self):
        self.vender()
        for malo in ({"fondo_inicial": "-5"}, {"efectivo_contado": "-1"}, {"fondo_inicial": "abc"}, {"fondo_inicial": "99999999"}):
            self.cerrar(**malo)
        self.assertFalse(Cierre.objects.exists())
        self.assertEqual(Venta.objects.filter(cierre__isnull=True).count(), 1)

    def test_avisa_si_hay_ventas_de_dias_anteriores_sin_cerrar(self):
        self.vender()
        Venta.objects.update(fecha=timezone.now() - timedelta(days=3))
        self.assertTrue(self.client.get("/cierre/").context["atrasadas"])
        self.assertContains(self.client.get("/cierre/"), "ventas de días anteriores")

    def test_ventas_antiguas_sin_metodo_se_muestran_aparte(self):
        Venta.objects.create(total=4000, neto=3361, iva=639)
        self.assertIn("", [m["clave"] for m in self.client.get("/cierre/").context["metodos"]])
        self.cerrar()
        self.assertEqual(Cierre.objects.get().total, 4000)

    def test_las_ventas_siguen_funcionando_tras_cerrar(self):
        self.vender(); self.cerrar()
        self.assertEqual(self.client.get("/historial/").context["n"], 1)
        self.assertEqual(self.client.get("/boleta/1/").status_code, 200)


class ImportarTests(TestCase):
    def test_importa_desde_pos_db(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "pos.db")
            c = sqlite3.connect(ruta)
            c.execute("CREATE TABLE productos (codigo TEXT, nombre TEXT, precio REAL, categoria TEXT, "
                      "var_nombre TEXT, var_precio REAL, es_menu INTEGER)")
            c.execute("CREATE TABLE config (clave TEXT, valor TEXT)")
            c.execute("CREATE TABLE menu_items (menu TEXT, item TEXT, variante INTEGER, cantidad INTEGER)")
            c.executemany("INSERT INTO menu_items VALUES (?,?,?,?)", [("M1", "001", 1, 2), ("M1", "NOEXISTE", 0, 1)])
            c.executemany("INSERT INTO productos VALUES (?,?,?,?,?,?,?)", [
                ("001", "Arroz", 4500.0, "Menú", "porción", 3000.0, 0),
                ("M1", "Menú combo", 9000.0, "Menú", "", None, 1)])
            c.execute("INSERT INTO config VALUES ('nombre_negocio','Dragón Rojo')")
            c.execute("INSERT INTO config VALUES ('impuesto','19')")
            c.commit(); c.close()
            call_command("importar_pos_db", ruta, verbosity=0)
        p = Producto.objects.get()
        self.assertEqual((p.codigo, p.precio, p.var_precio), ("001", 4500, 3000))
        m = Menu.objects.get()
        self.assertEqual((m.nombre, m.precio_especial), ("Menú combo", 9000))
        it = m.items.get()                                   # el componente inexistente se omite
        self.assertEqual((it.producto_id, it.variante, it.cantidad), (p.id, True, 2))
        self.assertEqual(Config.actual().nombre_negocio, "Dragón Rojo")


class SeguridadYNavegacionTests(TestCase):
    """Etapa 6: todo exige sesión, los trabajadores no entran a lo administrativo, y no hay enlaces muertos."""

    @classmethod
    def setUpTestData(cls):
        cls.jefe = User.objects.create_user("jefe", password="x", is_staff=True, first_name="Jefe")
        cls.mozo = User.objects.create_user("mozo", password="x", first_name="Mozo")
        cat = Categoria.objects.create(nombre="Platos")
        cls.prod = Producto.objects.create(codigo="A1", nombre="Arroz", precio=3000, categoria=cat)
        cls.venta = Venta.objects.create(neto=2521, iva=479, total=3000, metodo_pago="efectivo")
        DetalleVenta.objects.create(venta=cls.venta, nombre="Arroz", precio=3000, cantidad=1)
        cls.menu = Menu.objects.create(nombre="Combo")
        cls.cierre = Cierre.objects.create(usuario=cls.jefe, desde=timezone.now(), hasta=timezone.now(), n_ventas=0,
                                           total=0, descuentos=0, por_metodo={}, fondo_inicial=0,
                                           efectivo_esperado=0, efectivo_contado=0)

    def rutas(self):
        return [
            "/", "/panel/", "/venta/", "/historial/", f"/boleta/{self.venta.pk}/",
            "/productos/", "/productos/nuevo/", f"/productos/{self.prod.pk}/editar/",
            "/categorias/", "/categorias/nueva/", "/menus/", "/menus/nuevo/", f"/menus/{self.menu.pk}/editar/",
            "/usuarios/", "/usuarios/nuevo/", f"/usuarios/{self.mozo.pk}/editar/",
            "/estadisticas/", "/cierre/", f"/cierre/{self.cierre.pk}/", "/configuracion/",
        ]

    def test_sin_sesion_todo_redirige_al_login(self):
        for ruta in self.rutas():
            r = self.client.get(ruta)
            self.assertEqual(r.status_code, 302, ruta)
            self.assertTrue(r["Location"].startswith("/login/"), ruta)

    def test_post_sin_sesion_no_hace_nada(self):
        for ruta in ("/venta/crear/", f"/productos/{self.prod.pk}/eliminar/", f"/usuarios/{self.mozo.pk}/estado/", "/cierre/cerrar/"):
            self.assertEqual(self.client.post(ruta, {}).status_code, 302, ruta)
        self.assertTrue(Producto.objects.filter(pk=self.prod.pk).exists())
        self.assertEqual(Cierre.objects.count(), 1)

    def test_trabajador_solo_entra_a_venta_e_historial(self):
        self.client.login(username="mozo", password="x")
        libres = {"/", "/venta/", "/historial/", f"/boleta/{self.venta.pk}/"}
        for ruta in self.rutas():
            esperado = (200, 302) if ruta in libres else (403,)
            self.assertIn(self.client.get(ruta).status_code, esperado, ruta)
        self.assertEqual(self.client.post(f"/productos/{self.prod.pk}/eliminar/").status_code, 403)
        self.assertEqual(self.client.post("/cierre/cerrar/").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def _todas_las_rutas(self):
        """(nombre, url) de CADA ruta de caja.urls, sin lista escrita a mano: una ruta nueva entra sola."""
        from django.urls import reverse
        from . import urls as urls_caja
        return [(p.name, reverse(p.name, kwargs={"pk": 1} if "pk" in p.pattern.converters else {}))
                for p in urls_caja.urlpatterns]

    def test_todas_las_rutas_exigen_sesion_y_las_de_administracion_rechazan_al_trabajador(self):
        libres_para_trabajador = {"inicio", "venta", "crear_venta", "boleta", "imprimir_usb", "historial"}
        rutas = self._todas_las_rutas()
        self.assertGreaterEqual(len(rutas), 30)
        self.client.logout()
        for nombre, url in rutas:                                        # anónimo: nunca entra, ni por GET ni por POST
            for metodo in (self.client.get, self.client.post):
                r = metodo(url)
                self.assertEqual(r.status_code, 302, f"{metodo.__name__} {url}")
                self.assertTrue(r["Location"].startswith("/login/"), f"{metodo.__name__} {url}")
        self.client.login(username="mozo", password="x")
        for nombre, url in rutas:
            if nombre in libres_para_trabajador:
                continue
            for metodo in (self.client.get, self.client.post):           # trabajador: 403 en toda la administración
                self.assertEqual(metodo(url).status_code, 403, f"{metodo.__name__} {nombre} {url}")

    def test_administrador_abre_todas_las_secciones(self):
        self.client.login(username="jefe", password="x")
        for ruta in self.rutas():
            if ruta == "/":
                self.assertEqual(self.client.get(ruta).status_code, 302)
            else:
                self.assertEqual(self.client.get(ruta).status_code, 200, ruta)

    def test_no_hay_enlaces_muertos_en_el_menu(self):
        self.client.login(username="jefe", password="x")
        import re
        for ruta in ("/panel/", "/venta/", "/historial/"):
            html = self.client.get(ruta).content.decode()
            for href in set(re.findall(r'<a [^>]*href="(/[^"#?]*)"', html)):
                if href.startswith(("/logout", "/admin")):
                    continue
                self.assertIn(self.client.get(href).status_code, (200, 302), f"{ruta} -> {href}")

    def test_csrf_se_exige(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        c.login(username="jefe", password="x")
        self.assertEqual(c.post("/cierre/cerrar/", {}).status_code, 403)
        self.assertEqual(c.post(f"/productos/{self.prod.pk}/eliminar/").status_code, 403)

    def test_paginas_de_error_propias(self):
        self.client.login(username="mozo", password="x")
        r = self.client.get("/panel/")
        self.assertContains(r, "solo para administradores", status_code=403)
        r = self.client.get("/no-existe/")
        self.assertContains(r, "Página no encontrada", status_code=404)
        self.assertEqual(self.client.get("/boleta/99999/").status_code, 404)

    def test_texto_de_usuario_se_escapa(self):
        self.client.login(username="jefe", password="x")
        Producto.objects.create(codigo="X9", nombre="<script>alert(1)</script>", precio=100, categoria=self.prod.categoria)
        for ruta in ("/venta/", "/productos/"):
            self.assertNotContains(self.client.get(ruta), "<script>alert(1)</script>")

    def test_precio_del_navegador_se_ignora(self):
        self.client.login(username="mozo", password="x")
        r = self.client.post("/venta/crear/", _json({"items": [{"id": self.prod.pk, "cantidad": 1, "precio": 1}],
                                                          "metodo_pago": "efectivo"}), content_type="application/json")
        v = Venta.objects.order_by("-pk").first()
        self.assertEqual(v.total, 3000, r.content)


class ArranqueSeguroTests(TestCase):
    """T1: configuración de arranque en el local (se prueba en un proceso aparte con otro entorno)."""

    def ajustes(self, **env):
        import subprocess, sys
        base = {k: v for k, v in os.environ.items() if k not in ("DEBUG", "SECRET_KEY", "ALLOWED_HOSTS", "SECRET_KEY_FILE")}
        r = subprocess.run([sys.executable, "-c",
                            "from config import settings as s; print(s.SECRET_KEY); print(','.join(s.ALLOWED_HOSTS)); print(s.DEBUG)"],
                           env={**base, "DJANGO_SETTINGS_MODULE": "config.settings", **env}, capture_output=True, text=True,
                           cwd=str(settings.BASE_DIR))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("\n")

    def test_produccion_crea_clave_propia_y_la_reutiliza(self):
        with tempfile.TemporaryDirectory() as d:
            archivo = os.path.join(d, "clave")
            clave1 = self.ajustes(DEBUG="0", SECRET_KEY_FILE=archivo)[0]
            clave2 = self.ajustes(DEBUG="0", SECRET_KEY_FILE=archivo)[0]
            self.assertGreaterEqual(len(clave1), 50)
            self.assertNotIn("dev-solo", clave1)
            self.assertEqual(clave1, clave2)
            self.assertEqual(open(archivo).read().strip(), clave1)

    def test_la_variable_de_entorno_manda_sobre_el_archivo(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.ajustes(DEBUG="0", SECRET_KEY="mia", SECRET_KEY_FILE=os.path.join(d, "k"))[0], "mia")
            self.assertFalse(os.path.exists(os.path.join(d, "k")))

    def test_hosts_nunca_es_comodin_y_incluye_localhost(self):
        hosts = self.ajustes(DEBUG="0", SECRET_KEY="x")[1].split(",")
        self.assertNotIn("*", hosts)
        self.assertIn("localhost", hosts)
        self.assertIn("127.0.0.1", hosts)

    def test_hosts_del_entorno_reemplazan_la_deteccion(self):
        self.assertEqual(self.ajustes(DEBUG="0", SECRET_KEY="x", ALLOWED_HOSTS="caja.local, 192.168.1.5")[1],
                         "caja.local,192.168.1.5")

    def test_host_desconocido_es_rechazado(self):
        with self.settings(ALLOWED_HOSTS=["localhost"]):
            self.assertEqual(self.client.get("/login/", HTTP_HOST="malo.example.com").status_code, 400)


class SQLiteConcurrenciaTests(TestCase):
    """T2: base de datos en archivo real, varios hilos vendiendo a la vez (proceso aparte)."""

    def test_wal_y_escrituras_simultaneas(self):
        import subprocess, sys
        codigo = """
import threading, django
django.setup()
from django.core.management import call_command
from django.db import connection, connections
call_command('migrate', verbosity=0)
from caja.models import Venta
errores = []
def hilo():
    try:
        for _ in range(25):
            Venta.objects.create(neto=1, iva=0, total=1, metodo_pago='efectivo')
    except Exception as e:
        errores.append(repr(e))
    finally:
        connections.close_all()
ts = [threading.Thread(target=hilo) for _ in range(6)]
[t.start() for t in ts]; [t.join() for t in ts]
print(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0], Venta.objects.count(), errores)
"""
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, cwd=str(settings.BASE_DIR),
                               env={**os.environ, "DB_PATH": os.path.join(d, "t.sqlite3"), "DJANGO_SETTINGS_MODULE": "config.settings"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "wal 150 []")


class RespaldosTests(TestCase):
    """Respaldos y restauración sobre bases SQLite REALES (migradas por Django) en carpetas temporales."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import subprocess, sys
        cls.plantillas = tempfile.TemporaryDirectory()
        cls.completa = os.path.join(cls.plantillas.name, "completa.sqlite3")
        cls.antigua = os.path.join(cls.plantillas.name, "antigua.sqlite3")     # sistema anterior: solo hasta caja 0005
        for ruta, orden in ((cls.completa, ["migrate"]), (cls.antigua, ["migrate", "caja", "0005_cierre_contacto"])):
            r = subprocess.run([sys.executable, "manage.py", *orden, "-v0"], capture_output=True, text=True,
                               cwd=str(settings.BASE_DIR), env={**os.environ, "DB_PATH": ruta,
                                                                "DJANGO_SETTINGS_MODULE": "config.settings"})
            assert r.returncode == 0, r.stderr
            c = sqlite3.connect(ruta); c.execute("PRAGMA journal_mode=DELETE"); c.close()

    @classmethod
    def tearDownClass(cls):
        cls.plantillas.cleanup()
        super().tearDownClass()

    def setUp(self):
        import shutil
        from unittest import mock
        from pathlib import Path
        from . import respaldos
        self.r = respaldos
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.join(self.tmp.name, "pos.sqlite3")
        self.carpeta = os.path.join(self.tmp.name, "respaldos")
        shutil.copy(self.completa, self.base)
        self.poner_base(self.base, ["uno", "dos"])
        for p in (mock.patch.dict(os.environ, {"RESPALDOS_DIR": self.carpeta}),
                  mock.patch.object(respaldos, "base_actual", lambda: Path(self.base))):
            p.start()
            self.addCleanup(p.stop)

    def nueva(self, nombre, origen=None):
        import shutil
        ruta = os.path.join(self.tmp.name, nombre)
        shutil.copy(origen or self.completa, ruta)
        return ruta

    def poner_base(self, ruta, notas):
        """Inserta ventas con SQL directo; rellena solo las columnas obligatorias que existan en ese esquema
        (el de la versión anterior tiene menos), así no hay que actualizar esto con cada migración."""
        c = sqlite3.connect(ruta)
        c.execute("DELETE FROM caja_venta")
        dados = {"fecha": "'2026-01-01 10:00:00'", "neto": "1", "iva": "0", "total": "1", "nota": "?", "descuento": "0",
                 "metodo_pago": "'efectivo'"}
        for _, nombre, tipo, notnull, defecto, pk in c.execute("PRAGMA table_info(caja_venta)").fetchall():
            if notnull and defecto is None and not pk and nombre not in dados:
                dados[nombre] = "''" if tipo.startswith(("varchar", "text")) else "0"
        c.executemany(f"INSERT INTO caja_venta ({', '.join(dados)}) VALUES ({', '.join(dados.values())})", [(n,) for n in notas])
        c.commit(); c.close()

    def notas(self, ruta):
        c = sqlite3.connect(ruta)
        try:
            return [r[0] for r in c.execute("SELECT nota FROM caja_venta ORDER BY id")]
        finally:
            c.close()

    def sql(self, ruta, *ordenes):
        c = sqlite3.connect(ruta)
        for o in ordenes:
            c.execute(o)
        c.commit(); c.close()

    def assertBaseIntacta(self):
        self.assertEqual(self.notas(self.base), ["uno", "dos"])
        self.assertEqual([r for r in self.r.listar() if "antes-de-restaurar" in r["nombre"]], [])   # ni copia previa

    # ---- respaldos
    def test_respaldo_es_una_copia_completa_y_verificada(self):
        ruta = self.r.crear_respaldo("manual")
        self.assertTrue(ruta.name.startswith("respaldo-") and ruta.name.endswith("-manual.sqlite3"))
        self.assertEqual(self.notas(ruta), ["uno", "dos"])
        self.r.validar_respaldo(ruta)
        self.assertEqual([n for n in os.listdir(self.carpeta) if not n.endswith(".sqlite3")], [])   # sin restos

    def test_conserva_solo_los_ultimos_30(self):
        for _ in range(33):
            self.r.crear_respaldo("manual")
        self.assertEqual(len(self.r.listar()), 30)

    def test_respaldo_sin_base_da_error_claro(self):
        os.remove(self.base)
        with self.assertRaises(self.r.ErrorRespaldo):
            self.r.crear_respaldo()

    # ---- 1. respaldo válido
    def test_restaurar_un_respaldo_valido_recupera_datos_y_protege_la_base_actual(self):
        ruta = self.r.crear_respaldo("manual")
        self.poner_base(self.base, ["alterada"])
        seguridad = self.r.restaurar(ruta)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])
        self.assertEqual(self.notas(seguridad), ["alterada"])          # la base previa quedó guardada
        self.r.validar_respaldo(self.base)

    def test_respaldo_antiguo_legitimo_se_acepta(self):
        """Hecho con una versión anterior (solo migraciones hasta caja 0005): válido; `migrate` lo actualiza después."""
        vieja = self.nueva("vieja.sqlite3", self.antigua)
        self.poner_base(vieja, ["de antes"])
        self.r.validar_respaldo(vieja)
        self.r.restaurar(vieja)
        self.assertEqual(self.notas(self.base), ["de antes"])

    # ---- 2. solo caja_venta
    def test_archivo_que_solo_tiene_caja_venta_se_rechaza(self):
        falso = os.path.join(self.tmp.name, "falso.sqlite3")
        self.sql(falso, "CREATE TABLE caja_venta (id INTEGER PRIMARY KEY, nota TEXT)", "INSERT INTO caja_venta (nota) VALUES ('x')")
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "migraciones"):
            self.r.restaurar(falso)
        self.assertBaseIntacta()

    def test_base_ajena_o_vacia_se_rechaza(self):
        ajena = os.path.join(self.tmp.name, "ajena.sqlite3")
        self.sql(ajena, "CREATE TABLE otra (x)")
        vacia = os.path.join(self.tmp.name, "vacia.sqlite3")
        self.sql(vacia, "CREATE TABLE django_migrations (id INTEGER PRIMARY KEY, app TEXT, name TEXT, applied TEXT)")
        for malo in (ajena, vacia, os.path.join(self.tmp.name, "noexiste.sqlite3")):
            with self.assertRaises(self.r.ErrorRespaldo):
                self.r.restaurar(malo)
        self.assertBaseIntacta()

    # ---- 3. corrupto
    def test_archivo_corrupto_se_rechaza(self):
        basura = os.path.join(self.tmp.name, "basura.sqlite3")
        open(basura, "wb").write(b"esto no es sqlite" * 200)
        with self.assertRaises(self.r.ErrorRespaldo):
            self.r.restaurar(basura)
        dañado = self.nueva("dañado.sqlite3")                          # una base real con páginas destruidas
        with open(dañado, "r+b") as f:
            f.seek(4096 * 3); f.write(b"\x00\xff" * 4000)
        with self.assertRaises(self.r.ErrorRespaldo):
            self.r.restaurar(dañado)
        self.assertBaseIntacta()

    # ---- 4. incompatible
    def test_respaldos_incompatibles_se_rechazan(self):
        futura = self.nueva("futura.sqlite3")
        self.sql(futura, "INSERT INTO django_migrations (app, name, applied) VALUES ('caja', '0099_del_futuro', '2030-01-01')")
        sin_columna = self.nueva("sin_columna.sqlite3")
        self.sql(sin_columna, "ALTER TABLE caja_venta DROP COLUMN motivo_anulacion")
        sin_tabla = self.nueva("sin_tabla.sqlite3")
        self.sql(sin_tabla, "DROP TABLE caja_bloqueologin")
        sin_usuarios = self.nueva("sin_usuarios.sqlite3")
        self.sql(sin_usuarios, "DROP TABLE django_session")
        esperado = {futura: "más nueva", sin_columna: "motivo_anulacion", sin_tabla: "caja_bloqueologin",
                    sin_usuarios: "django_session"}
        for ruta, texto in esperado.items():
            with self.subTest(os.path.basename(ruta)), self.assertRaisesMessage(self.r.ErrorRespaldo, texto):
                self.r.restaurar(ruta)
        self.assertBaseIntacta()

    # ---- 4b. coherencia del historial de migraciones con el esquema físico
    def _sin_registro(self, nombre, *migraciones):
        ruta = self.nueva(nombre)
        for app, mig in migraciones:
            self.sql(ruta, f"DELETE FROM django_migrations WHERE app='{app}' AND name='{mig}'")
        return ruta

    def _sin_0010(self, ruta):
        """Quita también la migración 0010 (impresoras) —que depende de las anteriores— junto con sus dos tablas, para que
        el test se concentre en la migración que de verdad está simulando que falta."""
        self.sql(ruta, "DELETE FROM django_migrations WHERE app='caja' AND name='0010_impresoras'")
        self.sql(ruta, "DROP TABLE caja_trabajoimpresion")
        self.sql(ruta, "DROP TABLE caja_impresora")

    def test_ultima_migracion_sin_registro_pero_con_sus_tablas_se_rechaza(self):
        """Base completa a la que se le borró el registro de la última migración (caja.0010); sus tablas siguen ahí."""
        ruta = self._sin_registro("sin_0010.sqlite3", ("caja", "0010_impresoras"))
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "caja_impresora"):
            self.r.validar_respaldo(ruta)
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "inconsistente"):
            self.r.restaurar(ruta)
        self.assertBaseIntacta()

    def test_migracion_reciente_sin_registro_pero_con_sus_columnas_se_rechaza(self):
        """Base a la que se le borró el registro de caja.0009 (y 0010, que depende de ella); sus columnas siguen ahí."""
        ruta = self._sin_registro("sin_0009.sqlite3", ("caja", "0009_venta_impuesto"))
        self._sin_0010(ruta)
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "caja_venta.impuesto_incluido"):
            self.r.validar_respaldo(ruta)
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "inconsistente"):
            self.r.restaurar(ruta)
        self.assertBaseIntacta()

    def test_migracion_sin_registro_pero_con_su_tabla_se_rechaza(self):
        """caja.0007 crea la tabla caja_bloqueologin. Sin su registro (y sin los de las que dependen de ella) la tabla sobra."""
        ruta = self._sin_registro("sin_0007.sqlite3", ("caja", "0007_bloqueo_login"), ("caja", "0008_config_generico"),
                                  ("caja", "0009_venta_impuesto"))
        self._sin_0010(ruta)
        for tabla, cols in (("caja_config", ("id_fiscal_etiqueta", "impuesto_incluido", "impuesto_nombre", "moneda_antes",
                                             "moneda_simbolo", "separador_miles")),
                            ("caja_venta", ("impuesto_nombre", "impuesto_pct", "impuesto_incluido"))):
            for col in cols:
                self.sql(ruta, f"ALTER TABLE {tabla} DROP COLUMN {col}")          # deja solo la tabla huérfana
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "caja_bloqueologin"):
            self.r.validar_respaldo(ruta)

    def test_migracion_registrada_con_dependencia_sin_registro_se_rechaza(self):
        """0008 registrada pero sin el registro de 0007 (de la que depende)."""
        ruta = self._sin_registro("sin_0007_con_0008.sqlite3", ("caja", "0007_bloqueo_login"))
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "caja.0007_bloqueo_login"):
            self.r.validar_respaldo(ruta)

    def test_migraciones_sin_registro_pero_con_sus_columnas_se_rechazan(self):
        ruta = self._sin_registro("sin_0006.sqlite3", ("caja", "0006_anti_duplicado_anulacion"),
                                  ("caja", "0007_bloqueo_login"), ("caja", "0008_config_generico"),
                                  ("caja", "0009_venta_impuesto"))
        self._sin_0010(ruta)
        self.sql(ruta, "DROP TABLE caja_bloqueologin")                 # quedan las columnas de las migraciones 0006, 0008 y 0009
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "inconsistente"):
            self.r.validar_respaldo(ruta)

    def test_migracion_registrada_sin_sus_dependencias_se_rechaza(self):
        dentro_de_caja = self._sin_registro("sin_0003.sqlite3", ("caja", "0003_menus"))
        entre_apps = self._sin_registro("sin_contenttypes.sqlite3", ("contenttypes", "0001_initial"))
        for ruta, texto in ((dentro_de_caja, "caja.0003_menus"), (entre_apps, "contenttypes.0001_initial")):
            with self.subTest(texto), self.assertRaisesMessage(self.r.ErrorRespaldo, texto):
                self.r.validar_respaldo(ruta)
        with self.assertRaises(self.r.ErrorRespaldo):
            self.r.restaurar(dentro_de_caja)
        self.assertBaseIntacta()

    def test_historial_coherente_se_acepta_completo_y_en_cada_version_anterior(self):
        """Sin falsos rechazos: la base completa y la de la versión anterior (caja 0005) siguen siendo válidas."""
        self.r.validar_respaldo(self.completa)
        self.r.validar_respaldo(self.antigua)

    # ---- 4c. migraciones que eliminan o alteran objetos (límite del examen del esquema)
    def test_migracion_que_elimina_una_columna_sin_registro_se_detecta(self):
        """contenttypes.0002 elimina django_content_type.name. Aun dejando el historial consistente (sin las
        migraciones que dependen de ella) se rechaza: el historial dice que la columna debería existir."""
        c = sqlite3.connect(self.completa)
        cadena = c.execute("SELECT name FROM django_migrations WHERE app='auth' AND name >= '0006'").fetchall()
        c.close()
        ruta = self._sin_registro("sin_remove.sqlite3", ("contenttypes", "0002_remove_content_type_name"),
                                  *[("auth", n) for (n,) in cadena])
        with self.assertRaisesMessage(self.r.ErrorRespaldo, "django_content_type.name"):
            self.r.validar_respaldo(ruta)

    def test_limite_conocido_migracion_que_solo_altera_no_se_detecta_por_esquema(self):
        """auth.0012 solo altera un campo: sin registro no queda objeto sobrante, así que el examen del esquema no
        puede verlo (límite documentado). Lo cubre probar_migraciones, que aplica las pendientes en una copia."""
        ruta = self._sin_registro("sin_alter.sqlite3", ("auth", "0012_alter_user_first_name_max_length"))
        self.r.validar_respaldo(ruta)                      # se acepta: no hay forma fiable de rechazarla por esquema
        self.r.probar_migraciones(ruta)                    # y se comprueba que sus migraciones pendientes sí se aplican

    def test_probar_migraciones_no_modifica_el_respaldo_ni_la_base_actual(self):
        vieja = self.nueva("vieja.sqlite3", self.antigua)
        antes = open(vieja, "rb").read()
        self.r.probar_migraciones(vieja)
        self.assertEqual(open(vieja, "rb").read(), antes)               # el respaldo queda byte a byte igual
        self.assertEqual(self.notas(self.base), ["uno", "dos"])

    def test_si_las_migraciones_pendientes_fallan_no_se_toca_nada(self):
        from unittest import mock
        falla = mock.Mock(returncode=1, stderr="Traceback...\nsqlite3.OperationalError: no such column: x")
        bueno = self.nueva("bueno.sqlite3")
        with mock.patch.object(self.r.subprocess, "run", return_value=falla):
            with self.assertRaisesMessage(self.r.ErrorRespaldo, "no se puede actualizar"):
                self.r.restaurar(bueno)
        self.assertBaseIntacta()                                        # sin reemplazo y sin copia previa

    # ---- 4d. recuperar en un PC nuevo o con la base actual dañada (los casos reales para los que sirve restaurar)
    def test_restaurar_en_un_pc_nuevo_con_la_base_vacia(self):
        """Django crea un archivo de base vacío al arrancar cualquier comando: no debe impedir restaurar."""
        os.remove(self.base)
        self.sql(self.base, "PRAGMA journal_mode=WAL")                 # archivo vacío, sin tablas, como el de un PC nuevo
        origen = self.nueva("de_otro_pc.sqlite3")
        self.poner_base(origen, ["traida"])
        seguridad = self.r.restaurar(origen)
        self.assertIsNone(seguridad)                                    # no había nada que proteger
        self.assertEqual(self.notas(self.base), ["traida"])
        self.r.validar_respaldo(self.base)

    def test_restaurar_cuando_la_base_actual_esta_danada_guarda_una_copia_cruda_de_ella(self):
        origen = self.nueva("bueno.sqlite3")
        self.poner_base(origen, ["buena"])
        open(self.base, "wb").write(b"base destrozada" * 300)
        seguridad = self.r.restaurar(origen)
        self.assertEqual(self.notas(self.base), ["buena"])
        self.assertEqual(open(seguridad, "rb").read(), b"base destrozada" * 300)   # evidencia conservada
        self.assertIn("danada", os.path.basename(seguridad))
        self.assertEqual(self.r.listar(), [])                           # y no cuenta como respaldo válido ni se rota

    def test_comando_respaldar_con_base_vacia_no_falla(self):
        from django.core.management import call_command
        from io import StringIO
        os.remove(self.base)
        self.sql(self.base, "PRAGMA journal_mode=WAL")
        salida = StringIO()
        call_command("respaldar", "--motivo", "inicio", stdout=salida)
        self.assertIn("nada que respaldar", salida.getvalue())
        self.assertEqual(self.r.listar(), [])

    def test_el_comando_restaurar_funciona_aunque_la_base_este_destrozada(self):
        """Las verificaciones de arranque de Django abren la base; con un archivo roto el comando ni arrancaba."""
        import subprocess, sys
        pc = os.path.join(self.tmp.name, "pc"); os.makedirs(pc)
        base, bueno = os.path.join(pc, "pos.sqlite3"), self.nueva("bueno.sqlite3")
        self.poner_base(bueno, ["uno", "dos"])
        open(base, "wb").write(os.urandom(5000))
        r = subprocess.run([sys.executable, "manage.py", "restaurar", bueno, "--si"], capture_output=True, text=True,
                           cwd=str(settings.BASE_DIR), env={**os.environ, "DB_PATH": base, "RESPALDOS_DIR": os.path.join(pc, "r"),
                                                            "DJANGO_SETTINGS_MODULE": "config.settings"})
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        self.assertEqual(self.notas(base), ["uno", "dos"])
        self.assertTrue(any(n.startswith("base-danada-") for n in os.listdir(os.path.join(pc, "r"))))

    # ---- 5. la base original permanece intacta si la restauración falla
    def test_si_falla_la_restauracion_se_recupera_la_base_anterior(self):
        from unittest import mock
        bueno = self.nueva("bueno.sqlite3")
        self.poner_base(bueno, ["restaurada"])
        real = self.r._copiar

        def falla_al_reemplazar(origen, destino, *a, **k):
            if os.path.abspath(destino) == os.path.abspath(self.base):      # el reemplazo (no la copia de seguridad ni la prueba)
                open(destino, "wb").write(b"base a medio escribir" * 500)      # deja la base rota
                raise self.r.ErrorRespaldo("se cortó la luz")
            return real(origen, destino, *a, **k)
        with mock.patch.object(self.r, "_copiar", falla_al_reemplazar):
            with self.assertRaisesMessage(self.r.ErrorRespaldo, "Se recuperó la base anterior"):
                self.r.restaurar(bueno)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])                 # idéntica a la de antes
        self.r.validar_respaldo(self.base)
        self.assertEqual(len([r for r in self.r.listar() if "antes-de-restaurar" in r["nombre"]]), 1)   # copia previa se mantiene

    def test_si_falla_la_api_de_sqlite_se_recupera_reemplazando_el_archivo(self):
        from unittest import mock
        bueno = self.nueva("bueno.sqlite3")
        real = self.r._copiar

        def falla_siempre_tras_la_copia_previa(origen, destino, *a, **k):
            if os.path.abspath(destino) == os.path.abspath(self.base):      # todo lo que escriba sobre la base actual falla
                raise self.r.ErrorRespaldo("la API de SQLite no responde")
            return real(origen, destino, *a, **k)
        with mock.patch.object(self.r, "_copiar", falla_siempre_tras_la_copia_previa):
            with self.assertRaisesMessage(self.r.ErrorRespaldo, "Se recuperó la base anterior"):
                self.r.restaurar(bueno)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])

    def test_si_tambien_falla_la_recuperacion_se_indica_la_copia_de_seguridad(self):
        from unittest import mock
        bueno = self.nueva("bueno.sqlite3")
        real = self.r._copiar

        def todo_falla_tras_la_copia_previa(origen, destino, *a, **k):
            if os.path.abspath(destino) == os.path.abspath(self.base):      # todo lo que escriba sobre la base actual falla
                raise self.r.ErrorRespaldo("disco no disponible")
            return real(origen, destino, *a, **k)
        with mock.patch.object(self.r, "_copiar", todo_falla_tras_la_copia_previa), \
                mock.patch.object(self.r.shutil, "copyfile", side_effect=PermissionError("archivo en uso")):
            with self.assertRaises(self.r.ErrorRespaldo) as e:
                self.r.restaurar(bueno)
        self.assertIn("NO se pudo recuperar", str(e.exception))
        self.assertIn("antes-de-restaurar", str(e.exception))                   # dice dónde está la copia
        copia = self.r.listar()[0]["ruta"]
        self.assertEqual(self.notas(copia), ["uno", "dos"])

    def test_restauracion_validada_despues_de_copiar(self):
        """Si el reemplazo termina pero la base resultante no es válida, también se vuelve a la anterior."""
        from unittest import mock
        bueno = self.nueva("bueno.sqlite3")
        validar = self.r.validar_respaldo
        llamadas = []

        def valida_pero_falla_la_final(ruta):
            llamadas.append(str(ruta))
            if len(llamadas) == 3:               # 1: archivo, 2: copia previa, 3: base ya reemplazada
                raise self.r.ErrorRespaldo("quedó inconsistente")
            return validar(ruta)
        with mock.patch.object(self.r, "validar_respaldo", valida_pero_falla_la_final):
            with self.assertRaisesMessage(self.r.ErrorRespaldo, "Se recuperó la base anterior"):
                self.r.restaurar(bueno)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])

    # ---- comandos
    def test_comando_restaurar_pide_confirmacion(self):
        from unittest import mock
        from django.core.management.base import CommandError
        ruta = self.r.crear_respaldo("manual")
        self.poner_base(self.base, ["alterada"])
        with mock.patch("builtins.input", return_value="no"):
            with self.assertRaises(CommandError):
                call_command("restaurar", str(ruta), verbosity=0)
        self.assertEqual(self.notas(self.base), ["alterada"])           # cancelado: no cambió nada
        with mock.patch("builtins.input", return_value="RESTAURAR"):
            call_command("restaurar", str(ruta), verbosity=0)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])

    def test_comando_restaurar_ultimo_y_respaldar(self):
        call_command("respaldar", motivo="prueba", verbosity=0)
        self.poner_base(self.base, ["x"])
        call_command("restaurar", "ultimo", si=True, verbosity=0)
        self.assertEqual(self.notas(self.base), ["uno", "dos"])

    def test_comando_restaurar_rechaza_un_archivo_invalido_con_mensaje(self):
        from django.core.management.base import CommandError
        falso = os.path.join(self.tmp.name, "falso.sqlite3")
        self.sql(falso, "CREATE TABLE caja_venta (id INTEGER PRIMARY KEY)")
        with self.assertRaises(CommandError):
            call_command("restaurar", falso, si=True, verbosity=0)
        self.assertBaseIntacta()


class RespaldosWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.jefe = User.objects.create_user("jefe", password="x", is_staff=True)
        cls.mozo = User.objects.create_user("mozo", password="x")

    def test_boton_respaldar_solo_admin(self):
        from unittest import mock
        from pathlib import Path
        with mock.patch("caja.respaldos.crear_respaldo", return_value=Path("respaldo-1.sqlite3")) as m:
            self.client.login(username="mozo", password="x")
            self.assertEqual(self.client.post("/configuracion/respaldar/").status_code, 403)
            self.assertEqual(m.call_count, 0)
            self.client.login(username="jefe", password="x")
            r = self.client.post("/configuracion/respaldar/", follow=True)
            self.assertContains(r, "Respaldo creado")
            m.assert_called_once_with("manual")

    def test_cerrar_caja_hace_respaldo_y_si_falla_el_cierre_igual_queda(self):
        from unittest import mock
        from pathlib import Path
        Venta.objects.create(neto=1, iva=0, total=1000, metodo_pago="efectivo")
        self.client.login(username="jefe", password="x")
        with mock.patch("caja.respaldos.crear_respaldo", return_value=Path("r.sqlite3")) as m:
            self.client.post("/cierre/cerrar/", {"fondo_inicial": 0})
            m.assert_called_once_with("cierre")
        Venta.objects.create(neto=1, iva=0, total=500, metodo_pago="efectivo")
        with mock.patch("caja.respaldos.crear_respaldo", side_effect=OSError("disco lleno")):
            r = self.client.post("/cierre/cerrar/", {"fondo_inicial": 0}, follow=True)
        self.assertContains(r, "no se pudo crear el respaldo")
        self.assertEqual(Cierre.objects.count(), 2)


class MigracionAnulacionTests(TestCase):
    def test_vigentes_excluye_anuladas(self):
        u = User.objects.create_user("j", password="x", is_staff=True)
        a = Venta.objects.create(total=100)
        b = Venta.objects.create(total=200, anulada_en=timezone.now(), anulada_por=u, motivo_anulacion="error")
        self.assertEqual(list(Venta.objects.vigentes()), [a])
        self.assertTrue(b.anulada and not a.anulada)

    def test_token_es_unico_pero_varias_ventas_pueden_no_tenerlo(self):
        from django.db import IntegrityError, transaction
        Venta.objects.create(total=1)
        Venta.objects.create(total=2)                         # sin token (ventas antiguas): permitido
        Venta.objects.create(total=3, token="abc")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Venta.objects.create(total=4, token="abc")


class MigracionDatosAntiguosTests(TransactionTestCase):
    """La migración no debe perder ni alterar ventas que ya existían."""

    def test_ventas_antiguas_siguen_igual_tras_migrar(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        ex = MigrationExecutor(connection)
        ex.migrate([("caja", "0005_cierre_contacto")])
        try:
            Viejo = ex.loader.project_state([("caja", "0005_cierre_contacto")]).apps.get_model("caja", "Venta")
            Viejo.objects.create(neto=84, iva=16, total=100, metodo_pago="efectivo")
            ex = MigrationExecutor(connection)
            ex.migrate([("caja", "0006_anti_duplicado_anulacion")])
            v = ex.loader.project_state([("caja", "0006_anti_duplicado_anulacion")]).apps.get_model("caja", "Venta").objects.get()
            self.assertEqual((v.total, v.metodo_pago, v.cajero, v.token, v.anulada_en), (100, "efectivo", None, None, None))
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_etapa_8_conserva_rut_e_impuesto_de_las_ventas_existentes(self):
        """0008/0009: un negocio con RUT sigue llamándolo «RUT»; sus ventas con impuesto guardan el de la configuración."""
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        ex = MigrationExecutor(connection)
        ex.migrate([("caja", "0007_bloqueo_login")])
        try:
            apps = ex.loader.project_state([("caja", "0007_bloqueo_login")]).apps
            apps.get_model("caja", "Config").objects.create(nombre_negocio="Viejo", rut="76.1-2", iva_pct=18)
            V = apps.get_model("caja", "Venta")
            V.objects.create(neto=85, iva=15, total=100, metodo_pago="efectivo")
            V.objects.create(neto=100, iva=0, total=100, metodo_pago="efectivo")
            ex = MigrationExecutor(connection)
            ex.migrate([("caja", "0009_venta_impuesto")])
            c = Config.objects.get()
            self.assertEqual((c.id_fiscal_etiqueta, c.moneda_simbolo, c.impuesto_nombre, c.impuesto_incluido), ("RUT", "$", "IVA", True))
            con, sin = Venta.objects.get(iva=15), Venta.objects.get(iva=0)
            self.assertEqual((con.impuesto_nombre, float(con.impuesto_pct), con.impuesto_incluido), ("IVA", 18.0, True))
            self.assertEqual((sin.impuesto_nombre, float(sin.impuesto_pct)), ("", 0.0))
            self.assertEqual((con.total, sin.total), (100, 100))
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


class AntiDuplicadoTests(TestCase):
    """T5: un mismo cobro (token) nunca crea dos ventas; el cajero queda registrado."""

    def setUp(self):
        self.ana = User.objects.create_user("ana", password="x", first_name="Ana")
        self.client.login(username="ana", password="x")
        self.te = Producto.objects.create(codigo="T1", nombre="Té", precio=1000)

    def cobrar(self, token="a" * 32, cantidad=1, client=None, **extra):
        datos = {"items": [{"id": self.te.id, "cantidad": cantidad}], "metodo_pago": "efectivo", **extra}
        if token is not None:
            datos["token"] = token
        return (client or self.client).post("/venta/crear/", json.dumps(datos), content_type="application/json")

    def test_mismo_token_devuelve_la_misma_venta(self):
        r1, r2 = self.cobrar(), self.cobrar()
        self.assertEqual((r1.status_code, r2.status_code), (200, 200))
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(r1.json()["url"], r2.json()["url"])
        self.assertFalse(r1.json()["repetida"])
        self.assertTrue(r2.json()["repetida"])

    def test_tokens_distintos_son_ventas_distintas(self):
        self.cobrar("a" * 32); self.cobrar("b" * 32)
        self.assertEqual(Venta.objects.count(), 2)

    def test_sin_token_o_con_token_invalido_no_se_registra(self):
        for malo in (None, "", "corto", "x" * 100, "con espacios y &/%" + "a" * 20, 12345678901234567):
            self.assertEqual(self.cobrar(malo).status_code, 400, malo)
        self.assertEqual(Venta.objects.count(), 0)

    def test_reintento_tras_corte_recupera_la_venta_aunque_el_catalogo_haya_cambiado(self):
        r1 = self.cobrar()                                   # la respuesta "se pierde" en el cliente
        self.te.activo = False; self.te.precio = 5000; self.te.save()
        r2 = self.cobrar()                                   # el reintento no falla ni crea otra
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["url"], r1.json()["url"])
        self.assertEqual(Venta.objects.get().total, 1000)

    def test_un_error_de_validacion_no_consume_el_token(self):
        self.assertEqual(self.cobrar(cantidad=0).status_code, 400)
        self.assertEqual(self.cobrar(cantidad=2).status_code, 200)    # corregido el pedido, el mismo token sirve
        self.assertEqual(Venta.objects.get().total, 2000)

    def test_token_de_otro_usuario_no_se_reutiliza(self):
        self.cobrar()
        otro = User.objects.create_user("beto", password="x")
        c = self.client_class(); c.login(username="beto", password="x")
        self.assertEqual(self.cobrar(client=c).status_code, 409)
        self.assertEqual(Venta.objects.count(), 1)

    def test_peticion_que_llega_justo_en_medio_no_duplica(self):
        from unittest import mock
        from . import views
        original = views._armar_lineas

        def colada(items):                                    # otra petición con el mismo token termina mientras esta valida
            Venta.objects.create(total=1000, token="a" * 32, cajero=self.ana, metodo_pago="efectivo")
            return original(items)
        with mock.patch.object(views, "_armar_lineas", colada):
            r = self.cobrar()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["repetida"])
        self.assertEqual(Venta.objects.count(), 1)

    def _beto(self):
        User.objects.create_user("beto", password="x", first_name="Beto")
        c = self.client_class(); c.login(username="beto", password="x")
        return c

    def test_token_ajeno_nunca_revela_la_venta_en_ninguna_ruta(self):
        """Venta de Ana con token «a…»; Beto usa el mismo token por cada camino de recuperación."""
        from unittest import mock
        from . import views
        self.cobrar()                                          # venta de Ana
        beto = self._beto()
        real = views._venta_del_token

        def comprobar(r, ruta):
            self.assertEqual(r.status_code, 409, ruta)
            self.assertNotIn("url", r.json(), ruta)
            self.assertNotIn("folio", r.json(), ruta)
            self.assertEqual(Venta.objects.count(), 1, ruta)

        comprobar(self.cobrar(client=beto), "comprobación inicial")

        # Camino 2: la venta de Ana aparece justo mientras Beto valida (se detecta dentro de la transacción)
        llamadas = []

        def solo_la_ultima(token, usuario):                    # ignora la 1.ª comprobación (no vio nada todavía)
            llamadas.append(1)
            return None if len(llamadas) == 1 else real(token, usuario)
        with mock.patch.object(views, "_venta_del_token", solo_la_ultima):
            comprobar(self.cobrar(client=beto), "dentro de la transacción")
        self.assertEqual(len(llamadas), 2)

        # Camino 3: se pierde también la comprobación de la transacción y salta el IntegrityError
        llamadas.clear()

        def solo_tras_el_error(token, usuario):
            llamadas.append(1)
            return None if len(llamadas) <= 2 else real(token, usuario)
        with mock.patch.object(views, "_venta_del_token", solo_tras_el_error):
            comprobar(self.cobrar(client=beto), "IntegrityError")
        self.assertEqual(len(llamadas), 3)

    def test_el_mismo_cajero_sigue_recuperando_su_venta_por_todos_los_caminos(self):
        from unittest import mock
        from . import views
        original_r = self.cobrar()
        real = views._venta_del_token
        for ignoradas in (1, 2):                               # transacción / IntegrityError
            llamadas = []

            def parcial(token, usuario, ignoradas=ignoradas, llamadas=llamadas):
                llamadas.append(1)
                return None if len(llamadas) <= ignoradas else real(token, usuario)
            with mock.patch.object(views, "_venta_del_token", parcial):
                r = self.cobrar()
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["url"], original_r.json()["url"])
            self.assertTrue(r.json()["repetida"])
        self.assertEqual(Venta.objects.count(), 1)

    def test_se_registra_el_cajero_y_se_muestra(self):
        self.cobrar()
        v = Venta.objects.get()
        self.assertEqual(v.cajero, self.ana)
        self.assertIn("Atendió: Ana", texto_boleta(v, Config.actual()))
        self.assertContains(self.client.get("/historial/"), "Ana")
        self.assertContains(self.client.get(f"/boleta/{v.pk}/"), "atendió Ana")

    def test_ventas_antiguas_sin_cajero_se_muestran_bien(self):
        v = Venta.objects.create(total=100, neto=100, metodo_pago="efectivo")
        DetalleVenta.objects.create(venta=v, nombre="Algo", precio=100, cantidad=1)
        self.assertNotIn("Atendió", texto_boleta(v, Config.actual()))
        self.assertEqual(self.client.get("/historial/").status_code, 200)

    def test_hilos_simultaneos_con_el_mismo_token_crean_una_sola_venta(self):
        """Base de datos real en archivo y 6 peticiones a la vez con el mismo token."""
        import subprocess, sys
        codigo = """
import threading, json, django
django.setup()
from django.core.management import call_command
from django.db import connections
call_command('migrate', verbosity=0)
from django.contrib.auth.models import User
from django.test import Client
from caja.models import Producto, Venta
User.objects.create_user('u', password='x')
p = Producto.objects.create(codigo='T', nombre='Té', precio=1000)
res = []
def hilo():
    c = Client(HTTP_HOST='localhost'); c.login(username='u', password='x')
    r = c.post('/venta/crear/', json.dumps({'token': 'z' * 32, 'metodo_pago': 'efectivo', 'items': [{'id': p.id, 'cantidad': 1}]}), content_type='application/json')
    res.append(r.status_code)
    connections.close_all()
ts = [threading.Thread(target=hilo) for _ in range(6)]
[t.start() for t in ts]; [t.join() for t in ts]
print(sorted(res), Venta.objects.count())
"""
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, cwd=str(settings.BASE_DIR),
                               env={**os.environ, "DB_PATH": os.path.join(d, "t.sqlite3"), "DJANGO_SETTINGS_MODULE": "config.settings"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "[200, 200, 200, 200, 200, 200] 1")


class CierreGrandesVolumenesTests(TestCase):
    """T6: el cierre no depende de listas de ids y es seguro ante ventas que entran o cierres simultáneos."""

    @classmethod
    def setUpTestData(cls):
        cls.jefe = User.objects.create_user("jefe", password="x", is_staff=True)

    def setUp(self):
        self.client.login(username="jefe", password="x")

    def test_cierra_40000_ventas(self):
        Venta.objects.bulk_create([Venta(neto=1, iva=0, total=100 + i % 7, metodo_pago="efectivo" if i % 2 else "debito")
                                   for i in range(40000)], batch_size=2000)
        esperado = sum(v for v in Venta.objects.values_list("total", flat=True))
        r = self.client.post("/cierre/cerrar/", {"fondo_inicial": 1000}, follow=True)
        self.assertContains(r, "Caja cerrada")
        c = Cierre.objects.get()
        self.assertEqual((c.n_ventas, c.total), (40000, esperado))
        self.assertEqual(Venta.objects.filter(cierre__isnull=True).count(), 0)
        self.assertEqual(Venta.objects.filter(cierre=c).count(), 40000)
        en_efectivo = sum(m["total"] for m in c.por_metodo if m["clave"] == "efectivo")
        self.assertEqual(c.efectivo_esperado, 1000 + en_efectivo)

    def test_venta_que_entra_durante_el_cierre_queda_para_el_siguiente(self):
        from unittest import mock
        Venta.objects.create(neto=1, iva=0, total=1000, metodo_pago="efectivo")
        original = reportes.resumen

        def con_colada(ventas):
            Venta.objects.create(neto=1, iva=0, total=777, metodo_pago="efectivo")   # llega justo en ese momento
            return original(ventas)
        with mock.patch.object(reportes, "resumen", con_colada):
            self.client.post("/cierre/cerrar/", {})
        c = Cierre.objects.get()
        self.assertEqual((c.n_ventas, c.total), (1, 1000))
        tardia = Venta.objects.get(total=777)
        self.assertIsNone(tardia.cierre)
        self.client.post("/cierre/cerrar/", {})
        self.assertEqual(Cierre.objects.count(), 2)
        self.assertEqual(Cierre.objects.first().total, 777)

    def test_sistema_ocupado_da_mensaje_y_no_cierra_nada(self):
        from unittest import mock
        from django.db import OperationalError
        Venta.objects.create(neto=1, iva=0, total=1000, metodo_pago="efectivo")
        with mock.patch.object(Cierre.objects, "create", side_effect=OperationalError("database is locked")):
            r = self.client.post("/cierre/cerrar/", {}, follow=True)
        self.assertContains(r, "ocupado")
        self.assertEqual(Cierre.objects.count(), 0)
        self.assertEqual(Venta.objects.filter(cierre__isnull=True).count(), 1)

    def test_dos_cierres_simultaneos_crean_un_solo_cierre(self):
        import subprocess, sys
        codigo = """
import threading, django
django.setup()
from django.core.management import call_command
from django.db import connections
call_command('migrate', verbosity=0)
from django.contrib.auth.models import User
from django.test import Client
from caja.models import Venta, Cierre
User.objects.create_user('a', password='x', is_staff=True)
Venta.objects.bulk_create([Venta(neto=1, iva=0, total=100, metodo_pago='efectivo') for _ in range(500)])
res = []
def hilo():
    c = Client(HTTP_HOST='localhost'); c.login(username='a', password='x')
    r = c.post('/cierre/cerrar/', {}, follow=True)
    res.append(r.status_code)
    connections.close_all()
ts = [threading.Thread(target=hilo) for _ in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
print(res, Cierre.objects.count(), Cierre.objects.get().n_ventas, Venta.objects.filter(cierre__isnull=True).count())
"""
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, cwd=str(settings.BASE_DIR),
                               env={**os.environ, "DB_PATH": os.path.join(d, "t.sqlite3"), "RESPALDOS_DIR": os.path.join(d, "r"),
                                    "DJANGO_SETTINGS_MODULE": "config.settings"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "[200, 200] 1 500 0")


class AnulacionTests(TestCase):
    """T7: anular con motivo, usuario y fecha; nunca borrar; las anuladas no cuentan en ningún total."""

    def setUp(self):
        self.jefe = User.objects.create_user("jefe", password="x", is_staff=True, first_name="Jefa")
        self.mozo = User.objects.create_user("mozo", password="x")
        self.te = Producto.objects.create(codigo="T", nombre="Té", precio=1000)
        self.client.login(username="jefe", password="x")
        self.v1 = self.vender(2)
        self.v2 = self.vender(1)

    def vender(self, n):
        r = self.client.post("/venta/crear/", _json({"items": [{"id": self.te.id, "cantidad": n}], "metodo_pago": "efectivo"}),
                             content_type="application/json")
        return Venta.objects.get(pk=r.json()["folio"])

    def anular(self, v, motivo="Se equivocó el pedido", client=None):
        return (client or self.client).post(f"/venta/{v.pk}/anular/", {"motivo": motivo})

    def test_anula_y_guarda_motivo_usuario_y_fecha(self):
        antes = timezone.now()
        r = self.anular(self.v1)
        self.assertEqual(r.json(), {"ok": True})
        v = Venta.objects.get(pk=self.v1.pk)
        self.assertTrue(v.anulada)
        self.assertEqual((v.motivo_anulacion, v.anulada_por), ("Se equivocó el pedido", self.jefe))
        self.assertGreaterEqual(v.anulada_en, antes)
        self.assertEqual(Venta.objects.count(), 2)            # no se borra

    def test_el_motivo_es_obligatorio(self):
        for malo in ("", "   ", "ok", "a b"):
            r = self.anular(self.v1, malo)
            self.assertEqual(r.status_code, 422, malo)
        self.assertFalse(Venta.objects.get(pk=self.v1.pk).anulada)

    def test_el_trabajador_no_puede_anular(self):
        c = self.client_class(); c.login(username="mozo", password="x")
        self.assertEqual(self.anular(self.v1, client=c).status_code, 403)
        self.assertEqual(c.get(f"/venta/{self.v1.pk}/anular/").status_code, 403)
        self.assertFalse(Venta.objects.get(pk=self.v1.pk).anulada)
        self.assertNotContains(c.get(f"/boleta/{self.v1.pk}/"), "Anular venta")

    def test_no_se_anula_dos_veces_ni_una_venta_cerrada(self):
        self.anular(self.v1)
        r = self.anular(self.v1, "otro motivo distinto")
        self.assertEqual(r.status_code, 422)
        self.assertContains(r, "ya está anulada", status_code=422)
        self.assertEqual(Venta.objects.get(pk=self.v1.pk).motivo_anulacion, "Se equivocó el pedido")   # no se pisa
        self.client.post("/cierre/cerrar/", {})
        r = self.anular(self.v2)
        self.assertContains(r, "ya pertenece al cierre", status_code=422)
        self.assertFalse(Venta.objects.get(pk=self.v2.pk).anulada)
        self.assertContains(self.client.get(f"/boleta/{self.v2.pk}/"), "ya no se puede anular")

    def test_la_anulada_no_cuenta_en_panel_historial_estadisticas_ni_cierre(self):
        self.anular(self.v1)                                  # v1 = 2.000, v2 = 1.000
        self.assertEqual(self.client.get("/panel/").context["total"], 1000)
        h = self.client.get("/historial/")
        self.assertEqual((h.context["n"], h.context["total"], h.context["n_anuladas"]), (1, 1000, 1))
        self.assertContains(h, "ANULADA")
        hoy = timezone.localdate().isoformat()
        e = self.client.get(f"/estadisticas/?desde={hoy}&hasta={hoy}")
        self.assertEqual((e.context["resumen"]["n"], e.context["resumen"]["total"]), (1, 1000))
        self.assertEqual([p["c"] for p in e.context["productos"]], [1])
        c = self.client.get("/cierre/")
        self.assertEqual((c.context["resumen"]["n"], c.context["resumen"]["total"]), (1, 1000))
        self.client.post("/cierre/cerrar/", {"fondo_inicial": 500})
        cierre = Cierre.objects.get()
        self.assertEqual((cierre.n_ventas, cierre.total, cierre.efectivo_esperado), (1, 1000, 1500))
        self.assertEqual(Venta.objects.filter(cierre=cierre).count(), 2)     # la anulada también queda cerrada

    def test_cierre_con_solo_ventas_anuladas_no_se_cierra(self):
        self.anular(self.v1); self.anular(self.v2)
        r = self.client.post("/cierre/cerrar/", {}, follow=True)
        self.assertContains(r, "No hay ventas por cerrar")
        self.assertEqual(Cierre.objects.count(), 0)

    def test_comprobante_de_anulada_lo_dice(self):
        self.anular(self.v1)
        v = Venta.objects.get(pk=self.v1.pk)
        texto = texto_boleta(v, Config.actual())
        self.assertIn("VENTA ANULADA", texto)
        self.assertIn("Motivo: Se equivocó el pedido", texto)
        for linea in texto.splitlines():
            self.assertLessEqual(len(linea), Config.actual().columnas)
        self.assertNotIn("VENTA ANULADA", texto_boleta(Venta.objects.get(pk=self.v2.pk), Config.actual()))
        r = self.client.get(f"/boleta/{v.pk}/?auto=1")
        self.assertContains(r, "Venta anulada")
        self.assertNotContains(r, "window.print(), 300")      # una anulada no se imprime sola


class DescuentosPermisoTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_user("jefe", password="x", is_staff=True)
        self.mozo = User.objects.create_user("mozo", password="x")
        self.te = Producto.objects.create(codigo="T", nombre="Té", precio=1000)

    def vender(self, user, desc):
        c = self.client_class(); c.login(username=user, password="x")
        return c.post("/venta/crear/", _json({"items": [{"id": self.te.id, "cantidad": 2}], "metodo_pago": "efectivo",
                                              "descuento": desc}), content_type="application/json")

    def test_por_defecto_solo_el_administrador_da_descuentos(self):
        self.assertFalse(Config.actual().descuentos_trabajadores)
        r = self.vender("mozo", {"tipo": "monto", "valor": 500})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Venta.objects.count(), 0)
        self.assertEqual(self.vender("jefe", {"tipo": "monto", "valor": 500}).status_code, 200)
        self.assertEqual(Venta.objects.get().descuento, 500)

    def test_el_trabajador_vende_normal_sin_descuento(self):
        self.assertEqual(self.vender("mozo", {"tipo": "monto", "valor": 0}).status_code, 200)
        self.assertEqual(self.vender("mozo", None).status_code, 200)
        self.assertEqual(Venta.objects.count(), 2)

    def test_la_pantalla_oculta_el_descuento_al_trabajador(self):
        c = self.client_class(); c.login(username="mozo", password="x")
        self.assertNotContains(c.get("/venta/"), 'id="desc-valor"')
        self.client.login(username="jefe", password="x")
        self.assertContains(self.client.get("/venta/"), 'id="desc-valor"')

    def test_el_administrador_puede_habilitarlo_para_trabajadores(self):
        self.client.login(username="jefe", password="x")
        datos = {"nombre_negocio": "X", "iva_pct": "19", "papel": "80", "descuentos_trabajadores": "on",
                 "id_fiscal_etiqueta": "RUT", "moneda_simbolo": "$", "separador_miles": ".", "impuesto_nombre": "IVA"}
        self.assertEqual(self.client.post("/configuracion/", datos).status_code, 302)
        self.assertTrue(Config.actual().descuentos_trabajadores)
        self.assertEqual(self.vender("mozo", {"tipo": "porcentaje", "valor": 10}).status_code, 200)
        self.assertEqual(Venta.objects.get().descuento, 200)


class VentasProtegidasTests(TestCase):
    """T8: las ventas no se editan ni se borran, ni desde el administrador de Django ni desde el código."""

    def setUp(self):
        self.root = User.objects.create_superuser("root", password="x")
        self.v = Venta.objects.create(neto=1, iva=0, total=1000, metodo_pago="efectivo")
        DetalleVenta.objects.create(venta=self.v, nombre="Té", precio=1000, cantidad=1)
        self.client.login(username="root", password="x")

    def test_admin_de_django_solo_consulta(self):
        self.assertEqual(self.client.get("/admin/caja/venta/").status_code, 200)
        self.assertEqual(self.client.get(f"/admin/caja/venta/{self.v.pk}/change/").status_code, 200)     # modo consulta
        r = self.client.post(f"/admin/caja/venta/{self.v.pk}/change/", {"total": 1, "neto": 1, "iva": 0})
        self.assertIn(r.status_code, (302, 403))
        self.assertEqual(Venta.objects.get().total, 1000)
        self.assertEqual(self.client.get(f"/admin/caja/venta/{self.v.pk}/delete/").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/caja/venta/{self.v.pk}/delete/", {"post": "yes"}).status_code, 403)
        self.assertEqual(self.client.get("/admin/caja/venta/add/").status_code, 403)
        self.assertEqual(Venta.objects.count(), 1)
        self.assertNotContains(self.client.get(f"/admin/caja/venta/{self.v.pk}/change/"), "Guardar")

    def test_no_se_puede_borrar_desde_el_codigo(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.v.delete()
        with self.assertRaises(ProtectedError):
            Venta.objects.all().delete()
        self.assertEqual((Venta.objects.count(), DetalleVenta.objects.count()), (1, 1))

    def test_productos_y_categorias_siguen_editables_en_el_admin(self):
        p = Producto.objects.create(codigo="X", nombre="Algo", precio=100)
        self.assertEqual(self.client.get(f"/admin/caja/producto/{p.pk}/change/").status_code, 200)
        self.assertEqual(self.client.get("/admin/caja/categoria/").status_code, 200)


class LoginSeguroTests(TestCase):
    """T9: 5 fallos seguidos bloquean 5 minutos; el bloqueo vive en la base de datos (sobrevive a reinicios)."""

    def setUp(self):
        self.u = User.objects.create_user("ana", password="Clave-correcta-1", first_name="Ana")

    def entrar(self, usuario="ana", clave="mala", ip="10.0.0.1", client=None):
        return (client or self.client_class()).post("/login/", {"username": usuario, "password": clave}, REMOTE_ADDR=ip)

    def test_cinco_fallos_bloquean_aunque_luego_la_clave_sea_correcta(self):
        for _ in range(4):
            self.assertEqual(self.entrar().status_code, 200)
        r = self.entrar()                                   # el quinto fallo activa el bloqueo
        self.assertContains(r, "Demasiados intentos", status_code=429)
        c = self.client_class()
        r = self.entrar(clave="Clave-correcta-1", client=c)
        self.assertContains(r, "Demasiados intentos", status_code=429)
        self.assertNotIn("_auth_user_id", c.session)        # no se inició sesión

    def test_el_bloqueo_esta_en_la_base_de_datos_y_dura_5_minutos(self):
        for _ in range(5):
            self.entrar()
        b = BloqueoLogin.objects.get(clave="ana|10.0.0.1")
        espera = (b.bloqueado_hasta - timezone.now()).total_seconds()
        self.assertTrue(240 < espera <= 300, espera)
        # «Reinicio»: otro cliente y ningún estado en memoria: sigue bloqueado
        self.assertEqual(self.entrar(clave="Clave-correcta-1", client=self.client_class()).status_code, 429)

    def test_pasado_el_bloqueo_se_puede_entrar_y_se_limpia(self):
        for _ in range(5):
            self.entrar()
        BloqueoLogin.objects.update(bloqueado_hasta=timezone.now() - timedelta(seconds=1))
        r = self.entrar(clave="Clave-correcta-1")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(BloqueoLogin.objects.count(), 0)

    def test_un_acierto_reinicia_la_cuenta(self):
        for _ in range(4):
            self.entrar()
        self.assertEqual(self.entrar(clave="Clave-correcta-1").status_code, 302)
        for _ in range(4):
            self.assertEqual(self.entrar().status_code, 200)      # vuelve a empezar: aún sin bloqueo

    def test_fallos_antiguos_no_cuentan(self):
        for _ in range(4):
            self.entrar()
        BloqueoLogin.objects.update(ultimo_fallo=timezone.now() - timedelta(minutes=20))
        self.assertEqual(self.entrar().status_code, 200)
        self.assertEqual(BloqueoLogin.objects.get().fallos, 1)

    def test_el_bloqueo_es_por_usuario_y_equipo(self):
        for _ in range(5):
            self.entrar()
        self.assertEqual(self.entrar(ip="10.0.0.2", clave="Clave-correcta-1").status_code, 302)   # otro equipo entra
        User.objects.create_user("beto", password="Clave-correcta-2")
        self.assertEqual(self.entrar("beto", "Clave-correcta-2").status_code, 302)               # otro usuario, mismo equipo
        self.assertEqual(self.entrar("ANA ", "x").status_code, 429)                                 # mayúsculas/espacios: igual clave

    def test_usuario_inexistente_se_trata_igual(self):
        for _ in range(4):
            r = self.entrar("fantasma")
            self.assertContains(r, "Usuario o contraseña incorrectos")
        self.assertContains(self.entrar("fantasma"), "Demasiados intentos", status_code=429)

    def test_el_administrador_de_django_usa_el_mismo_login(self):
        r = self.client.get("/admin/login/?next=/admin/")
        self.assertRedirects(r, "/login/?next=/admin/", fetch_redirect_response=False)

    def test_la_sesion_dura_12_horas(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 12 * 3600)
        r = self.entrar(clave="Clave-correcta-1")
        self.assertEqual(r.cookies["sessionid"]["max-age"], 12 * 3600)


class TokenPersistenteEnPantallaTests(TestCase):
    """T3: la pantalla guarda el token pendiente en sessionStorage (el comportamiento en el navegador se
    comprueba a mano; ver README, «Pruebas manuales»). Aquí se verifica lo que aporta el servidor."""

    def setUp(self):
        self.ana = User.objects.create_user("ana", password="x")
        self.client.login(username="ana", password="x")

    def test_la_pantalla_trae_el_codigo_de_persistencia_y_el_usuario(self):
        r = self.client.get("/venta/")
        self.assertContains(r, "sessionStorage")
        self.assertContains(r, 'CLAVE_COBRO = "cobro-pendiente"')
        self.assertContains(r, f"USUARIO = {self.ana.pk};")         # un token guardado por otro usuario no se reutiliza
        self.assertContains(r, "olvidarIntento()")

    def test_aviso_cuando_el_cobro_ya_estaba_registrado(self):
        v = Venta.objects.create(neto=1, iva=0, total=1000, metodo_pago="efectivo", cajero=self.ana)
        self.assertContains(self.client.get(f"/boleta/{v.pk}/?auto=1&repetida=1"), "Este cobro ya estaba registrado")
        self.assertNotContains(self.client.get(f"/boleta/{v.pk}/?auto=1"), "Este cobro ya estaba registrado")


class ImpresionUsbTests(TestCase):
    """La impresora USB se libera siempre (con o sin error); se simula escpos porque no hay impresora en las pruebas."""

    def _con_impresora(self, falla_en=None):
        import sys, types
        from unittest import mock
        creadas = []

        class Usb:
            def __init__(self, vid, pid):
                self.cerrada, self.vid = False, (vid, pid)
                creadas.append(self)

            def text(self, t):
                if falla_en == "text":
                    raise OSError("recurso ocupado")

            def cut(self):
                pass

            def close(self):
                self.cerrada = True
        paquete, modulo = types.ModuleType("escpos"), types.ModuleType("escpos.printer")
        modulo.Usb = Usb
        parche = mock.patch.dict(sys.modules, {"escpos": paquete, "escpos.printer": modulo})
        parche.start()
        self.addCleanup(parche.stop)
        return creadas

    def test_cierra_la_impresora_al_terminar(self):
        from .impresion import imprimir
        creadas = self._con_impresora()
        imprimir("hola", Config(imp_vid="0x04b8", imp_pid="0x0202"))
        self.assertEqual(len(creadas), 1)
        self.assertEqual(creadas[0].vid, (0x04b8, 0x0202))
        self.assertTrue(creadas[0].cerrada)

    def test_cierra_la_impresora_tambien_si_falla_y_da_un_error_claro(self):
        from .impresion import ErrorImpresora, imprimir
        creadas = self._con_impresora(falla_en="text")
        with self.assertRaisesMessage(ErrorImpresora, "No se pudo imprimir"):
            imprimir("hola", Config(imp_vid="04b8", imp_pid="0202"))
        self.assertTrue(creadas[0].cerrada)

    def test_sin_configurar_no_intenta_abrir_nada(self):
        from .impresion import ErrorImpresora, imprimir
        creadas = self._con_impresora()
        with self.assertRaisesMessage(ErrorImpresora, "no está configurada"):
            imprimir("hola", Config(imp_vid="", imp_pid=""))
        self.assertEqual(creadas, [])


class ArranqueWindowsTests(TestCase):
    """Lo que el .bat necesita de Python: códigos de salida fiables y mensajes claros (el .bat en sí no se puede probar aquí)."""

    def _correr(self, *orden, base):
        import subprocess, sys
        return subprocess.run([sys.executable, "manage.py", *orden], capture_output=True, text=True, cwd=str(settings.BASE_DIR),
                              env={**os.environ, "DB_PATH": base, "DJANGO_SETTINGS_MODULE": "config.settings"})

    def test_comprobar_admin_distingue_sin_administrador_de_un_error(self):
        from django.contrib.auth.models import User
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, "b.sqlite3")
            self.assertEqual(self._correr("migrate", "-v0", base=base).returncode, 0)
            self.assertEqual(self._correr("comprobar_admin", base=base).returncode, 3)        # nadie: pedir el primero
            self._correr("shell", "-c", "from django.contrib.auth.models import User; User.objects.create_user('m', password='x')", base=base)
            self.assertEqual(self._correr("comprobar_admin", base=base).returncode, 3)        # un trabajador no basta
            self._correr("shell", "-c", "from django.contrib.auth.models import User; User.objects.create_superuser('j', password='x')", base=base)
            self.assertEqual(self._correr("comprobar_admin", base=base).returncode, 0)
            self._correr("shell", "-c", "from django.contrib.auth.models import User; User.objects.update(is_active=False)", base=base)
            self.assertEqual(self._correr("comprobar_admin", base=base).returncode, 3)        # administrador desactivado

    def test_un_error_real_no_se_confunde_con_falta_de_administrador(self):
        with tempfile.TemporaryDirectory() as d:
            roto = os.path.join(d, "roto.sqlite3")
            open(roto, "wb").write(os.urandom(5000))
            codigo = self._correr("comprobar_admin", base=roto).returncode
            self.assertNotIn(codigo, (0, 3))                                                    # el .bat lo trata como error

    def test_restaurar_explica_un_archivo_bloqueado(self):
        from unittest import mock
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with mock.patch("caja.respaldos.restaurar", side_effect=PermissionError(13, "El proceso no tiene acceso al archivo")):
            with self.assertRaisesMessage(CommandError, "Cierra el sistema web"):
                call_command("restaurar", "x.sqlite3", "--si")

class ImpuestoConfigurableTests(TestCase):
    """Etapa 8: el impuesto puede venir incluido en el precio o sumarse; cada venta guarda el suyo."""

    def setUp(self):
        User.objects.create_user("jefe", password="x", is_staff=True)
        self.client.login(username="jefe", password="x")
        self.p = Producto.objects.create(codigo="1", nombre="Café", precio=1000)

    def config(self, **c):
        Config.objects.filter(pk=Config.actual().pk).update(**c)

    def vender(self, cantidad=1, **extra):
        r = self.client.post("/venta/crear/", _json({"metodo_pago": "efectivo", "items": [{"id": self.p.id, "cantidad": cantidad}], **extra}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        return Venta.objects.latest("id")

    def test_calculo_con_impuesto_incluido_no_cambia(self):
        self.assertEqual(calcular_totales(11900, 19), (10000, 1900, 11900))
        self.assertEqual(calcular_totales(1000, 0), (1000, 0, 1000))

    def test_calculo_con_impuesto_sumado(self):
        self.assertEqual(calcular_totales(10000, 19, incluido=False), (10000, 1900, 11900))
        self.assertEqual(calcular_totales(1000, 0, incluido=False), (1000, 0, 1000))
        self.assertEqual(calcular_totales(25, 10, incluido=False), (25, 3, 28))          # 2,5 -> 3 (mitad hacia arriba)
        self.assertEqual(calcular_totales(1, 19.5, incluido=False), (1, 0, 1))           # 0,195 -> 0
        self.assertEqual(calcular_totales(100, 7.5, incluido=False), (100, 8, 108))      # 7,5 -> 8
        self.assertEqual(calcular_totales(1000, 19.1, incluido=False), (1000, 191, 1191))   # float sin error binario

    def test_el_calculo_entero_coincide_con_el_del_navegador(self):
        """venta.html calcula Math.floor((base*pct10+500)/1000): se recorre un rango amplio comparando ambas fórmulas."""
        for pct in (0.5, 5, 7.5, 10, 16, 18, 19, 19.5, 21):
            for base in list(range(0, 400)) + [999, 1500, 2995, 12345, 99999, 1234567]:
                esperado = (base * round(pct * 10) + 500) // 1000
                self.assertEqual(calcular_totales(base, pct, incluido=False)[1], esperado if pct else 0, (pct, base))

    def test_venta_con_impuesto_sumado_de_punta_a_punta(self):
        self.config(iva_pct=10, impuesto_nombre="Sales tax", impuesto_incluido=False, moneda_simbolo="US$")
        v = self.vender(cantidad=3, descuento={"tipo": "monto", "valor": 500})          # base 2.500 + 250
        self.assertEqual((v.neto, v.iva, v.total, v.descuento), (2500, 250, 2750, 500))
        self.assertEqual((v.impuesto_nombre, float(v.impuesto_pct), v.impuesto_incluido), ("Sales tax", 10.0, False))
        t = texto_boleta(v, Config.actual())
        self.assertIn("Sales tax 10%", t)
        self.assertNotIn("incluido", t)
        self.assertIn("US$2750", t.replace(".", ""))
        pagina = self.client.get(f"/boleta/{v.pk}/")
        self.assertContains(pagina, "Sales tax 10%")
        self.assertContains(pagina, "Subtotal neto")

    def test_venta_con_impuesto_incluido_dice_incluido(self):
        v = self.vender(cantidad=10)                                                    # 19% incluido en 10.000
        self.assertEqual((v.neto, v.iva, v.total, v.impuesto_incluido), (8403, 1597, 10000, True))
        self.assertIn("IVA 19% incluido", texto_boleta(v, Config.actual()))

    def test_reimprimir_no_cambia_si_despues_se_cambia_la_configuracion(self):
        v = self.vender(cantidad=10)
        antes = texto_boleta(v, Config.actual())
        self.config(iva_pct=5, impuesto_nombre="IGV", impuesto_incluido=False)
        v.refresh_from_db()
        self.assertEqual(texto_boleta(v, Config.actual()), antes)
        self.assertEqual(self.vender().iva, 50)                                         # y las nuevas ya usan el impuesto nuevo

    def test_sin_impuesto_no_muestra_lineas(self):
        self.config(iva_pct=0)
        t = texto_boleta(self.vender(), Config.actual())
        self.assertNotIn("IVA", t)
        self.assertNotIn("Neto", t)

    def test_pantalla_de_venta_entrega_el_impuesto_al_navegador(self):
        self.config(iva_pct=19.5, impuesto_nombre="IGV", impuesto_incluido=False)
        r = self.client.get("/venta/")
        for esperado in ('"pct10": 195', '"incluido": false', '"nombre": "IGV"'):
            self.assertContains(r, esperado)


class CargarEjemploTests(TestCase):
    def test_cada_tipo_carga_sus_productos_y_es_repetible(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        for tipo, muestra in (("comida-china", "Arroz chaufa"), ("cafeteria", "Cappuccino"), ("minimarket", "Leche entera 1 L")):
            call_command("cargar_ejemplo", "--tipo", tipo, stdout=__import__("io").StringIO())
            self.assertTrue(Producto.objects.filter(nombre=muestra).exists(), tipo)
        total = Producto.objects.count()
        call_command("cargar_ejemplo", "--tipo", "cafeteria", stdout=__import__("io").StringIO())
        self.assertEqual(Producto.objects.count(), total)                       # no duplica
        self.assertTrue(all(p.categoria and len(p.codigo) <= 20 for p in Producto.objects.all()))
        with self.assertRaises(CommandError):
            call_command("cargar_ejemplo", "--tipo", "inexistente")

    def test_sin_tipo_sigue_cargando_los_de_siempre(self):
        from django.core.management import call_command
        call_command("cargar_ejemplo", stdout=__import__("io").StringIO())
        self.assertEqual(Producto.objects.count(), 7)
        self.assertTrue(Producto.objects.filter(nombre="Arroz chaufa").exists())
