import json
from datetime import timedelta
import os
import sqlite3
import tempfile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .boleta import calcular_totales, fmt, texto_boleta
from .models import Categoria, Config, DetalleVenta, Menu, MenuItem, Producto, Venta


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
        return self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": items, "nota": nota}),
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
            self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": items}), content_type="application/json")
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
        self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 2}]}),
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
        r = self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 1}]}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)
        self.client.post(f"/productos/{self.arroz.pk}/estado/")           # se puede volver a activar
        self.arroz.refresh_from_db()
        self.assertTrue(self.arroz.activo)

    def test_eliminar_producto_conserva_ventas(self):
        self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": [{"id": self.arroz.id, "cantidad": 1}]}),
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
        return self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": items}), content_type="application/json")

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
        r = self.client.post("/venta/crear/", json.dumps({"metodo_pago": "efectivo", "items": [{"menu": m.id, "cantidad": 2, "precio": 1}]}),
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
        User.objects.create_user("mozo", password="x")
        self.client.login(username="mozo", password="x")        # un trabajador (no administrador) puede vender
        self.arroz = Producto.objects.create(codigo="1", nombre="Arroz chaufa", precio=4000)
        self.te = Producto.objects.create(codigo="2", nombre="Té", precio=1000)

    def vender(self, items=None, **extra):
        datos = {"items": items or [{"id": self.arroz.id, "cantidad": 2}, {"id": self.te.id, "cantidad": 2}],
                 "metodo_pago": "efectivo"}                      # subtotal 10.000
        datos.update(extra)
        return self.client.post("/venta/crear/", json.dumps(datos), content_type="application/json")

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
