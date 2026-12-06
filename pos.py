"""
POS sencillo para restaurante  (v5)
Python + CustomTkinter + SQLite

Ejecutar:   python pos.py
Requiere:   pip install customtkinter
"""
import os
import re
import sys
import csv
import contextlib
import subprocess
import sqlite3
import datetime
import textwrap
import unicodedata
import customtkinter as ctk
from tkinter import ttk, messagebox
from tkinter import font as tkfont

# ===================== CONFIGURACIÓN TÉCNICA =====================
# Los datos del negocio (nombre, RUT, dirección, etc.) se editan DENTRO del
# programa, en la pestaña "Configuración". Aquí solo van rutas.
# Todo se guarda junto a este archivo, sin importar desde dónde lo abras.
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
DB = os.path.join(BASE_DIR, "pos.db")
CARPETA_TICKETS = os.path.join(BASE_DIR, "tickets")
CARPETA_CIERRES = os.path.join(BASE_DIR, "cierres")
CARPETA_RESPALDOS = os.path.join(BASE_DIR, "respaldos")
# =================================================================

TODAS = "\x00todas"          # valores internos de los botones "Todas" y "Menús" (no se muestran)
MENUS = "\x00menus"
AZUL, GRIS = "#1f6aa5", "#7a8a99"

DEFAULTS = {
    "nombre_negocio": "Mi Restaurante", "nombre_jefe": "", "rut": "", "direccion": "",
    "telefono": "", "mensaje_final": "Gracias por su visita",
    "impuesto": "0", "moneda": "$", "decimales": "0", "papel": "58",
    "imp_vid": "", "imp_pid": "", "idioma": "es",
}
CFG = dict(DEFAULTS)

# ------------------------------ IDIOMA ------------------------------
# Solo se traduce lo que ves al USAR el programa (botones, títulos, avisos).
# Los tickets, los archivos de cierre y tus nombres de productos NO se traducen.
# Para cambiar o corregir una traducción, edita el texto chino de aquí abajo.
ZH = {
    # pestañas
    "Venta": "销售", "Productos": "商品", "Secciones": "分类", "Reporte del día": "今日报表",
    "Cierres": "结账记录", "Configuración": "设置",
    # comunes
    "Todas": "全部", "(Sin sección)": "(无分类)", "Código": "编号", "Producto": "商品",
    "Precio": "价格", "Cant.": "数量", "Importe": "小计", "Nombre": "名称", "Sección": "分类",
    "Guardar": "保存", "Nuevo": "新建", "Eliminar": "删除", "Agregar": "添加", "Total": "合计",
    "Hora": "时间", "Ticket": "小票", "Cantidad": "数量", "Error": "错误", "Menú": "套餐",
    "Extras": "附加", "Quitar": "移除",
    "Menús": "套餐", "Mis menús": "我的套餐", "Buscar menú…": "搜索套餐…", "Precio del menú": "套餐价格",
    "El precio lo pones tú; no se calcula solo.": "价格由你自己设定,不会自动计算。",
    "Tipo": "类型", "Normal": "正常", "Variante": "变体", "Guardar menú": "保存套餐",
    "Agregar a la venta": "加入订单", "Quitar del menú": "从套餐中移除", "Agregar al menú": "添加到套餐",
    "Buscar producto…": "搜索商品…",
    "Elige un producto y, si tiene variante (porción), elige el tipo.": "选择商品;如果有变体(单点),请选择类型。",
    "Agregar el mismo producto y tipo otra vez cambia su cantidad.": "再次添加同一商品和类型会更新数量。",
    "Elige un producto de la lista de la derecha.": "请从右侧列表选择商品。",
    "Ese código ya pertenece a un menú.": "该编号已被套餐使用。",
    "Ese código ya pertenece a un producto normal; usa otro.": "该编号已被普通商品使用,请换一个。",
    "Guarda el menú primero (o elígelo de la lista).": "请先保存套餐(或从列表中选择)。",
    "¿Eliminar el menú {cod}? Las ventas pasadas no se afectan.": "确定删除套餐 {cod} 吗?以往的销售记录不受影响。",
    "Buscar producto (nombre, código, sección o variante)": "搜索商品(名称、编号、分类或变体)",
    "Buscar por nombre, código, sección o variante…": "按名称、编号、分类或变体搜索…",
    "Los menús (con contenido) se crean en la pestaña «Menús».": "带内容的套餐请在“套餐”页创建。", "Vaciar": "清空", "Limpiar": "清除",
    # venta
    "Buscar producto (nombre, código o sección)": "搜索商品(名称、编号或分类)",
    "Doble clic o Enter para agregar. Después escribe la cantidad.": "双击或按回车添加,然后输入数量。",
    "Pedido actual": "当前订单", "Cantidad:": "数量:", "Escribe el número y pulsa Enter": "输入数字后按回车",
    "Neto: ": "净额:", "IVA incluido: ": "含增值税:", "TOTAL: ": "合计:",
    "COBRAR E IMPRIMIR": "结账并打印",
    "La cantidad debe ser un número entero.": "数量必须是整数。",
    "Búsqueda": "搜索", "No hay productos que coincidan.": "没有匹配的商品。",
    "Cobrar": "结账", "El pedido está vacío.": "订单是空的。",
    "Elegir opción": "选择规格", "¿Cuál quieres agregar?": "请选择要添加的规格",
    "Impresora": "打印机", "No se pudo imprimir: {e}\nSe muestra en pantalla.": "无法打印:{e}\n已改为在屏幕上显示。",
    # productos
    "Código (vacío = automático)": "编号(留空=自动)", "Variante (opcional)": "变体(可选)",
    "Precio variante": "变体价格", "ej: Solo porción": "例如:单点(不含米饭)",
    "Contenido del menú…": "套餐内容…", "Contenido:": "内容:",
    "Contenido: (sin contenido)": "内容:(无)",
    "Para cambiar un precio: selecciona el producto, edita el precio y pulsa Guardar. "
    "Clic en zona vacía o Esc = deseleccionar.":
        "要修改价格:选中商品,修改价格后点击保存。点击空白处或按 Esc 可取消选择。",
    "Filtrar por nombre, código o sección…": "按名称、编号或分类筛选…",
    "El precio debe ser un número válido.": "价格必须是有效数字。",
    "El nombre es obligatorio.": "名称不能为空。",
    "Para la variante escribe nombre y precio (o deja ambos vacíos).": "变体需要同时填写名称和价格(或都留空)。",
    "El precio de la variante debe ser un número válido.": "变体价格必须是有效数字。",
    "Selecciona un producto de la tabla.": "请先在表格中选择商品。",
    "¿Eliminar el producto {cod}? Las ventas pasadas no se afectan.": "确定删除商品 {cod} 吗?以往的销售记录不受影响。",
    "Contenido del menú": "套餐内容", "(sin nombre)": "(未命名)",
    "Buscar producto para agregar": "搜索要添加的商品", "Agregar →": "添加 →",
    "Lo que incluye el menú": "套餐包含的内容", "Listo": "完成",
    "Agregar otra vez el mismo producto cambia su cantidad.": "再次添加同一商品会更新其数量。",
    "Elige un producto de la lista de la izquierda.": "请从左侧列表选择商品。",
    "La cantidad debe ser un número entero mayor que 0.": "数量必须是大于 0 的整数。",
    # secciones
    "Nombre de la sección": "分类名称", "Renombrar": "重命名",
    "Ejemplos: Colaciones, Aperitivos, Menú, Bebidas, Postres. Para renombrar: selecciona una, "
    "escribe el nombre nuevo y pulsa Renombrar. Clic en zona vacía o Esc = deseleccionar.":
        "示例:午餐、开胃菜、套餐、饮料、甜点。重命名:选中一个分类,输入新名称,点击“重命名”。点击空白处或按 Esc 取消选择。",
    "Nº de productos": "商品数量", "Productos de la sección seleccionada": "所选分类中的商品",
    "Escribe un nombre.": "请输入名称。", "Esa sección ya existe.": "该分类已存在。",
    "Selecciona una sección y escribe el nombre nuevo.": "请选择分类并输入新名称。",
    "Ya existe una sección con ese nombre.": "已存在同名分类。",
    "Selecciona una sección de la tabla.": "请先在表格中选择分类。",
    "¿Eliminar la sección '{n}'?\nSus productos NO se borran, quedan sin sección.":
        "确定删除分类“{n}”吗?\n其中的商品不会被删除,只是变为无分类。",
    # reporte
    "Ventas del día: {n}   |   Total: {m}": "今日销售:{n} 笔   |   合计:{m}",
    "CERRAR DÍA": "结束营业(日结)", "Anular venta": "作废订单", "Reimprimir ticket": "重新打印小票",
    "Actualizar": "刷新",
    "Selecciona una venta para ver su detalle. Si te equivocaste, usa «Anular venta» y vuelve a "
    "ingresar el pedido correcto.": "选择一笔订单查看明细。如果输错了,请使用“作废订单”,然后重新录入正确的订单。",
    "Ventas aún sin cerrar": "尚未日结的销售", "Detalle de la venta seleccionada": "所选订单明细",
    "Ventas: {n}   ·   Productos: {u}   ·   Horario: {h}": "订单:{n} 笔   ·   商品:{u} 件   ·   时间:{h}",
    "Reimprimir": "重新打印", "Selecciona una venta de la tabla.": "请先在表格中选择订单。",
    "Anular": "作废", "Selecciona la venta que quieres anular.": "请选择要作废的订单。",
    "¿Anular la venta #{v} por {m}?\nSe borra del contador del día y no se puede deshacer.":
        "确定作废订单 #{v}(金额 {m})吗?\n将从今日统计中删除,无法恢复。",
    "Cerrar día": "日结", "No hay ventas abiertas para cerrar.": "没有可日结的销售。",
    "Se guardará el registro de {n} ventas por {m} y el contador volverá a 0.\n¿Continuar?":
        "将保存 {n} 笔销售(合计 {m}),计数将归零。\n是否继续?",
    "Día cerrado": "日结完成",
    "Registro guardado en la pestaña «Cierres».\nArchivo para Excel:\n{r}":
        "记录已保存到“结账记录”页。\nExcel 文件:\n{r}",
    # cierres
    "Historial de días cerrados": "已日结的历史记录", "Eliminar registro": "删除记录",
    "Exportar a Excel (CSV)": "导出为 Excel (CSV)",
    "Selecciona un cierre para ver lo que se vendió y sus tickets.": "选择一条日结记录,查看销售汇总和小票。",
    "N°": "编号", "Fecha de cierre": "日结时间", "Ventas": "订单数",
    "Tickets de este cierre (doble clic = ver ticket)": "本次日结的小票(双击查看)",
    "Cierre N° {n}  —  {f}": "日结 #{n}  —  {f}",
    "Exportar": "导出", "Selecciona un cierre de la tabla.": "请先在表格中选择日结记录。",
    "Archivo para Excel guardado en:\n{r}": "Excel 文件已保存到:\n{r}",
    "¿Eliminar el registro del cierre N° {n} y todas sus ventas?\n"
    "No se puede deshacer (el archivo CSV, si existe, no se borra).":
        "确定删除日结 #{n} 及其所有销售记录吗?\n无法恢复(CSV 文件如果存在不会被删除)。",
    # configuración
    "Datos que aparecen en el ticket": "小票上显示的信息", "Nombre del negocio": "店名",
    "Nombre del dueño / jefe": "店主/负责人姓名", "RUT": "税号 (RUT)",
    "Dirección (calle y comuna)": "地址(街道和区)", "Teléfono": "电话",
    "Mensaje al final del ticket": "小票末尾留言",
    "(Los campos que dejes vacíos no se imprimen)": "(留空的项目不会打印)",
    "Precios e impuesto": "价格与税", "IVA % incluido en los precios (0 = no mostrar, 19 = IVA)": "价格中已含的增值税 %(0 = 不显示,19 = 增值税)",
    "Símbolo de moneda": "货币符号", "Decimales": "小数位", "Ancho del papel": "纸张宽度",
    "Impresora térmica USB (opcional)": "USB 热敏打印机(可选)",
    "Vendor ID (hex, ej: 04b8)": "厂商 ID(十六进制,如 04b8)",
    "Product ID (hex, ej: 0e15)": "产品 ID(十六进制,如 0e15)",
    "GUARDAR CONFIGURACIÓN": "保存设置", "Vista previa del ticket": "小票预览",
    "El impuesto debe ser un número entre 0 y 99.": "税率必须是 0 到 99 之间的数字。",
    "Los IDs de la impresora deben estar en hexadecimal (ej: 04b8).": "打印机 ID 必须是十六进制(如 04b8)。",
    "El nombre del negocio no puede estar vacío.": "店名不能为空。",
    "Guardado. Los próximos tickets usarán estos datos.": "已保存。之后的小票将使用这些信息。",
}


ZH.update({
    # v5: textos nuevos
    "Cerrar": "关闭", "Imprimir": "打印", "Salir": "退出",
    "Hay un pedido sin cobrar.\n¿Salir de todos modos?": "还有未结账的订单。\n仍要退出吗?",
    "Guardar cambios": "保存修改", "Agregar producto": "添加商品", "Código (no se puede cambiar)": "编号(不可修改)",
    "Editando: {n}": "正在编辑:{n}", "Producto nuevo": "新商品",
    "1. Busca o elige un producto": "1. 搜索或选择商品",
    "Nombre, código o sección…  (Enter = agregar)": "名称、编号或分类…(回车=添加)",
    "Agregar al pedido →": "加入订单 →", "(o doble clic en el producto)": "(或双击商品)",
    "2. Pedido actual": "2. 当前订单",
    "Todavía no hay productos en el pedido.\nBusca uno a la izquierda y pulsa Enter.": "订单里还没有商品。\n请在左侧搜索商品并按回车。",
    "o escribe el número y Enter (0 = quitar)": "或输入数字后按回车(0=移除)",
    "Teclado: 1 = primera · 2 = segunda · Esc = cancelar": "键盘:1=第一个 · 2=第二个 · Esc=取消",
    "Incluye: ": "包含:",
    "⚠ Este menú no tiene contenido: agrégalo en la pestaña «Menús» para que salga en el ticket.": "⚠ 此套餐没有内容:请在“套餐”页添加,小票上才会显示。",
    "¿Quitar todos los productos del pedido?": "要清空订单中的所有商品吗?",
    "Venta #{n} cobrada: {m}": "订单 #{n} 已结账:{m}",
    "Variante = otra versión del mismo producto con otro precio (ej. colación «Solo porción»). Al vender, el programa preguntará cuál agregar.":
        "变体 = 同一商品的另一种规格和价格(例如午餐“单点”)。销售时程序会询问要添加哪一种。",
    "Para cambiar un precio: haz clic en el producto de la tabla, edita el precio y pulsa «Guardar cambios». Clic en zona vacía o Esc = producto nuevo.":
        "修改价格:点击表格中的商品,修改价格后点“保存修改”。点击空白处或按 Esc = 新商品。",
    "Ya existe «{n}» con el código {c}.\nUsa otro código, o haz clic en él en la tabla para editarlo.":
        "已存在编号为 {c} 的“{n}”。\n请换一个编号,或在表格中点击它进行编辑。",
    "Producto guardado: {n}": "商品已保存:{n}",
    "¿Eliminar el producto {cod} ({n})? Las ventas pasadas no se afectan.": "确定删除商品 {cod}({n})吗?以往的销售记录不受影响。",
    "También se quitará de {k} menú(s) donde está incluido.": "也会从包含它的 {k} 个套餐中移除。",
    "Producto eliminado.": "商品已删除。", "Contenido": "内容",
    "Haz clic en un menú para verlo o editarlo.": "点击套餐可查看或编辑。",
    "Lo que incluye el menú (esto sale en el ticket)": "套餐包含的内容(会显示在小票上)",
    "Elige un producto, la cantidad (y el tipo si tiene variante) y pulsa «Agregar al menú» o haz doble clic. Si repites un producto, solo cambia su cantidad.":
        "选择商品和数量(有变体时再选类型),点“添加到套餐”或双击。重复添加同一商品只会更改数量。",
    "{n} prod.": "{n} 项", "⚠ vacío": "⚠ 空", "Menú nuevo": "新套餐", "Editando menú: {n}": "正在编辑套餐:{n}",
    "cambios sin guardar": "有未保存的修改",
    "Selecciona en la tabla el producto que quieres quitar del menú.": "请在表格中选择要从套餐中移除的商品。",
    "Tienes cambios sin guardar en el menú que estabas editando.\n¿Descartarlos?": "当前套餐有未保存的修改。\n要放弃吗?",
    "Menú sin contenido": "套餐没有内容",
    "Este menú no tiene productos adentro, así que el ticket no mostrará qué incluye.\n¿Guardarlo así?":
        "此套餐里没有任何商品,小票上不会显示它包含什么。\n仍要这样保存吗?",
    "Menú guardado: {n}": "套餐已保存:{n}", "Menú eliminado.": "套餐已删除。",
    "Sección agregada: {n}": "已添加分类:{n}", "Sección renombrada: {a} → {b}": "分类已重命名:{a} → {b}",
    "Sección eliminada.": "分类已删除。",
    "Ejemplos: Colaciones, Aperitivos, Menú, Bebidas, Postres. Para renombrar: haz clic en una sección de la tabla, escribe el nombre nuevo y pulsa Renombrar. Clic en zona vacía o Esc = deseleccionar.":
        "示例:午餐、开胃菜、套餐、饮料、甜点。重命名:点击表格中的分类,输入新名称,点击“重命名”。点击空白处或按 Esc 取消选择。",
    "Ver / reimprimir ticket": "查看/重新打印小票",
    "Haz clic en una venta para ver su detalle (doble clic = ver su ticket). Si te equivocaste, usa «Anular venta» y vuelve a ingresar el pedido correcto.":
        "点击一笔订单查看明细(双击=查看小票)。如果输错了,请使用“作废订单”,然后重新录入正确的订单。",
    "Todavía no hay ventas.\nCuando cobres, aparecerán aquí.": "还没有订单。\n结账后会显示在这里。",
    "Venta #{v} anulada.": "订单 #{v} 已作废。",
    "Registro guardado en la pestaña «Cierres».\nArchivo para Excel:\n{r}\n\n¿Abrir la carpeta?":
        "记录已保存到“结账记录”页。\nExcel 文件:\n{r}\n\n要打开所在文件夹吗?",
    "Haz clic en un cierre para ver lo que se vendió y sus tickets.": "点击一条日结记录,查看销售汇总和小票。",
    "Todavía no hay días cerrados.\nUsa «CERRAR DÍA» en «Reporte del día».": "还没有日结记录。\n请在“今日报表”页点“结束营业(日结)”。",
    "Tickets de este cierre": "本次日结的小票", "Ver ticket": "查看小票",
    "Elige un ticket de la lista para verlo.": "请先在列表中选择小票。",
    "Archivo para Excel guardado en:\n{r}\n\n¿Abrir la carpeta?": "Excel 文件已保存到:\n{r}\n\n要打开所在文件夹吗?",
    "Cierre N° {n} eliminado.": "日结 #{n} 已删除。",
    "Imprimir ticket de prueba": "打印测试小票", "Así se verá impreso (papel de {n} mm)": "打印效果预览({n} mm 纸)",
    "Cambios sin guardar": "有未保存的修改", "Ticket de prueba": "测试小票",
})


def t(texto):
    """Devuelve el texto en el idioma elegido (español por defecto)."""
    return ZH.get(texto, texto) if CFG.get("idioma") == "zh" else texto


def fuente(tam, negrita=False):
    fam = "Microsoft YaHei" if CFG.get("idioma") == "zh" else "Arial"
    return (fam, tam, "bold") if negrita else (fam, tam)


def sin_secc():
    return t("(Sin sección)")


# ---------------------------- BASE DE DATOS ----------------------------
def conectar():
    return sqlite3.connect(DB)


def iniciar_db():
    with conectar() as c:
        c.execute("CREATE TABLE IF NOT EXISTS config (clave TEXT PRIMARY KEY, valor TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS categorias (nombre TEXT PRIMARY KEY COLLATE NOCASE)")
        c.execute("""CREATE TABLE IF NOT EXISTS productos (
            codigo TEXT PRIMARY KEY, nombre TEXT NOT NULL,
            precio REAL NOT NULL, categoria TEXT DEFAULT '')""")
        c.execute("""CREATE TABLE IF NOT EXISTS ventas (
            id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL,
            subtotal REAL, impuesto REAL, total REAL, cierre_id INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS detalle_venta (
            id INTEGER PRIMARY KEY AUTOINCREMENT, venta_id INTEGER, codigo TEXT,
            nombre TEXT, precio REAL, cantidad INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS cierres (
            id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT,
            n_ventas INTEGER, total REAL, archivo TEXT)""")
        # Contenido de los menús: el menú "menu" incluye "cantidad" del producto "item"
        # (variante=1 -> en su versión de variante, ej. "solo porción")
        menu_items_nueva = c.execute("SELECT 1 FROM sqlite_master WHERE name='menu_items'").fetchone() is None
        c.execute("""CREATE TABLE IF NOT EXISTS menu_items (
            menu TEXT, item TEXT, variante INTEGER DEFAULT 0, cantidad INTEGER,
            PRIMARY KEY (menu, item, variante))""")
        # Migración desde versiones anteriores
        if "cierre_id" not in [r[1] for r in c.execute("PRAGMA table_info(ventas)")]:
            c.execute("ALTER TABLE ventas ADD COLUMN cierre_id INTEGER")
        cols_p = [r[1] for r in c.execute("PRAGMA table_info(productos)")]
        if "var_nombre" not in cols_p:
            c.execute("ALTER TABLE productos ADD COLUMN var_nombre TEXT DEFAULT ''")
        if "var_precio" not in cols_p:
            c.execute("ALTER TABLE productos ADD COLUMN var_precio REAL")
        if "extra" not in [r[1] for r in c.execute("PRAGMA table_info(detalle_venta)")]:
            c.execute("ALTER TABLE detalle_venta ADD COLUMN extra TEXT DEFAULT ''")
        if "es_menu" not in cols_p:
            c.execute("ALTER TABLE productos ADD COLUMN es_menu INTEGER DEFAULT 0")
        if menu_items_nueva and c.execute("SELECT 1 FROM sqlite_master WHERE name='componentes'").fetchone():
            # menús creados con la versión anterior
            c.execute("INSERT OR IGNORE INTO menu_items (menu, item, variante, cantidad) "
                      "SELECT menu, item, 0, cantidad FROM componentes")
            c.execute("UPDATE productos SET es_menu=1 WHERE codigo IN (SELECT DISTINCT menu FROM menu_items)")
        c.execute("INSERT OR IGNORE INTO categorias (nombre) "
                  "SELECT DISTINCT categoria FROM productos WHERE categoria <> ''")
        if c.execute("SELECT COUNT(*) FROM productos").fetchone()[0] == 0:
            c.executemany("INSERT OR IGNORE INTO categorias VALUES (?)",
                          [("Colaciones",), ("Aperitivos",), ("Menú",), ("Bebidas",)])
            c.executemany("INSERT INTO productos (codigo, nombre, precio, categoria) VALUES (?,?,?,?)", [
                ("001", "Colación del día", 3500, "Colaciones"),
                ("002", "Rollito primavera", 1500, "Aperitivos"),
                ("003", "Wantán frito", 2000, "Aperitivos"),
                ("004", "Arroz chaufa", 4500, "Menú"),
                ("005", "Chapsui de pollo", 5000, "Menú"),
                ("006", "Té", 1000, "Bebidas"),
                ("007", "Bebida", 1500, "Bebidas"),
            ])
    cargar_config()


def cargar_config():
    CFG.clear()
    CFG.update(DEFAULTS)
    with conectar() as c:
        for k, v in c.execute("SELECT clave, valor FROM config"):
            if k in DEFAULTS:
                CFG[k] = v


def guardar_config(datos):
    with conectar() as c:
        c.executemany("INSERT INTO config (clave, valor) VALUES (?,?) "
                      "ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor", list(datos.items()))
    CFG.update(datos)


def secciones():
    with conectar() as c:
        return [r[0] for r in c.execute("SELECT nombre FROM categorias ORDER BY rowid")]


def siguiente_codigo():
    with conectar() as c:
        cods = [r[0] for r in c.execute("SELECT codigo FROM productos")]
    nums = [int(x) for x in cods if x.isdigit()]
    return str(max(nums, default=0) + 1).zfill(3)


def nombres_productos():
    with conectar() as c:
        return dict(c.execute("SELECT codigo, nombre FROM productos"))


def componentes_de(codigo):
    """[(item, variante, texto, cantidad)] de un menú; texto = nombre (y la variante si corresponde)."""
    with conectar() as c:
        filas = c.execute("SELECT m.item, m.variante, p.nombre, p.var_nombre, m.cantidad FROM menu_items m "
                          "JOIN productos p ON p.codigo = m.item WHERE m.menu=? ORDER BY m.rowid",
                          (codigo,)).fetchall()
    return [(i, v, f"{n} ({vn})" if v and vn else n, q) for i, v, n, vn, q in filas]


def norm(texto):
    """Minúsculas y sin tildes, para buscar sin que importen mayúsculas ni acentos."""
    s = unicodedata.normalize("NFD", (texto or "").casefold())
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


def buscar_productos(texto="", seccion=None, solo_menus=None, orden="nombre"):
    """Busca en código, nombre, sección y variante (ej. 'porción').
    Con texto, primero salen los que su CÓDIGO empieza igual (ideal si usas códigos tipo P01, C01).
    solo_menus: None = todo, True = solo menús, False = sin menús.
    Devuelve filas (codigo, nombre, precio, categoria, var_nombre, var_precio, es_menu)."""
    q = norm(texto.strip())
    with conectar() as c:
        filas = c.execute("SELECT codigo, nombre, precio, categoria, var_nombre, var_precio, es_menu "
                          "FROM productos").fetchall()
    res = []
    for f in filas:
        cod, nom, _, cat, vn, _, em = f
        if solo_menus is True and not em:
            continue
        if solo_menus is False and em:
            continue
        if seccion is not None and (cat or "") != seccion:
            continue
        rango = 3
        if q:
            if not any(q in norm(x) for x in (cod, nom, cat, vn)):
                continue
            nc = norm(cod)
            rango = 0 if nc == q else 1 if nc.startswith(q) else 2 if q in nc else 3
        res.append((rango, norm(cod) if orden == "codigo" else norm(nom), f))
    res.sort(key=lambda r: (r[0], r[1]))
    return [r[2] for r in res]


# ------------------------- FORMATO DE NÚMEROS -------------------------
def fmt(x):
    """1500 -> 1.500   (con 2 decimales: 1.500,00)"""
    s = f"{x:,.{int(CFG['decimales'])}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def money(x):
    return f"{CFG['moneda']}{fmt(x)}"


def plain(x):
    """Número para mostrar en un campo de texto: 1500.0 -> 1500, 30.5 -> 30.5"""
    return f"{x:.2f}".rstrip("0").rstrip(".")


def parse_num(s):
    """Acepta 1500, 1.500, 30,5, 30.5, $1.500"""
    s = s.strip().replace("$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    return float(s)


def pct_impuesto():
    try:
        return float(CFG["impuesto"])
    except ValueError:
        return 0.0


def calcular_totales(bruto):
    """Los precios YA incluyen el IVA: el total es la suma de los precios, sin recargo.
    Devuelve (neto, iva_incluido, total)."""
    d = int(CFG["decimales"])
    total = round(bruto, d)
    neto = round(total / (1 + pct_impuesto() / 100), d)
    return neto, round(total - neto, d), total



# ------------------------------- TICKETS -------------------------------
# (El ticket se imprime siempre en español, sin importar el idioma de la pantalla)
def centrar(texto, w):
    return [l.center(w) for l in (textwrap.wrap(texto, w) or [""])]


def contenido_lineas(extra, cant=1):
    """Contenido de un menú -> lista de textos ('Arroz chaufa', '2 x Pollo').
    'extra' guarda las cantidades POR menú; aquí se multiplican por los menús vendidos."""
    res = []
    for linea in (extra or "").split("\n"):
        linea = linea.strip()
        if not linea:
            continue
        m = re.match(r"(\d+) x (.*)", linea)
        if m:
            q = int(m.group(1)) * cant
            linea = m.group(2) if q == 1 else f"{q} x {m.group(2)}"
        res.append(linea)
    return res


def armar_ticket(numero, fecha, items, sub, imp, tot):
    """items: lista de (nombre, precio, cantidad) o (nombre, precio, cantidad, extra).
    'extra' son líneas de texto (el contenido de un menú) que salen bajo el producto."""
    w = 48 if CFG["papel"] == "80" else 32
    L = centrar(CFG["nombre_negocio"], w)
    if CFG["nombre_jefe"]:
        L += centrar(CFG["nombre_jefe"], w)
    if CFG["rut"]:
        L += centrar("RUT: " + CFG["rut"], w)
    if CFG["direccion"]:
        L += centrar(CFG["direccion"], w)
    if CFG["telefono"]:
        L += centrar("Tel: " + CFG["telefono"], w)
    L += ["-" * w] + centrar(f"Ticket #{numero}", w) + centrar(fecha, w) + ["-" * w]
    for it in items:
        nombre, precio, cant = it[:3]
        extra = it[3] if len(it) > 3 and it[3] else ""
        L += textwrap.wrap(nombre, w) or [""]
        izq = f"  {cant} x {fmt(precio)}"
        der = fmt(cant * precio)
        L.append(izq + der.rjust(max(1, w - len(izq))))
        for texto in contenido_lineas(extra, cant):
            L += textwrap.wrap(texto, w, initial_indent="    - ", subsequent_indent="      ")
    L.append("-" * w)

    def linea(etiqueta, valor):
        der = money(valor)
        return etiqueta + der.rjust(max(1, w - len(etiqueta)))
    if imp > 0:
        L += [linea("Neto", sub), linea(f"IVA {plain(pct_impuesto())}%", imp)]
    L.append(linea("TOTAL", tot))
    if CFG["mensaje_final"]:
        L += [""] + centrar(CFG["mensaje_final"], w)
    return "\n".join(L)


def lineas_venta(venta_id):
    """[(nombre, precio, cantidad, contenido_del_menu)] de una venta.
    Si la venta no guardó el contenido (ventas antiguas) se toma el del menú actual."""
    with conectar() as c:
        filas = c.execute("SELECT nombre, precio, cantidad, COALESCE(extra, ''), codigo FROM detalle_venta "
                          "WHERE venta_id=? ORDER BY id", (venta_id,)).fetchall()
    res = []
    for nombre, precio, cant, extra, codigo in filas:
        if not extra:
            extra = "\n".join(f"{q} x {n}" for _, _, n, q in componentes_de(codigo))
        res.append((nombre, precio, cant, extra))
    return res


def ticket_texto(venta_id):
    with conectar() as c:
        v = c.execute("SELECT fecha, subtotal, impuesto, total FROM ventas WHERE id=?",
                      (venta_id,)).fetchone()
    return armar_ticket(venta_id, v[0], lineas_venta(venta_id), v[1], v[2], v[3])


def impresora_usb():
    try:
        v, p = CFG["imp_vid"].strip(), CFG["imp_pid"].strip()
        if v and p:
            return int(v, 16), int(p, 16)
    except ValueError:
        pass
    return None


def crear_papel(padre, texto, papel=None):
    """Cuadro con aspecto de rollo de papel: ancho justo para las columnas del ticket (32 u 48)."""
    cols = 48 if (papel or CFG["papel"]) == "80" else 32
    fuente_t = ("Courier New", 13)
    ancho = tkfont.Font(family="Courier New", size=13).measure("0") * cols + 36
    caja = ctk.CTkTextbox(padre, font=fuente_t, wrap="none", width=ancho, fg_color="white",
                          text_color="#1a1a1a", border_width=1, border_color="#b9b9b9", corner_radius=4)
    caja.pack(side="top", fill="y", expand=True, pady=(0, 4))
    caja.insert("1.0", texto)
    caja.configure(state="disabled")
    return caja


def ventana_texto(parent, titulo, texto):
    """Muestra un ticket en pantalla (Esc o Enter para cerrar)."""
    win = ctk.CTkToplevel(parent)
    win.title(titulo)
    cols = 48 if CFG["papel"] == "80" else 32
    win.geometry(f"{tkfont.Font(family='Courier New', size=13).measure('0') * cols + 90}x600")
    win.lift()
    win.attributes("-topmost", True)
    win.after(400, lambda: win.attributes("-topmost", False))
    win.after(100, win.focus)
    win.bind("<Escape>", lambda e: win.destroy())
    win.bind("<Return>", lambda e: win.destroy())
    botones = ctk.CTkFrame(win, fg_color="transparent")
    botones.pack(side="bottom", pady=(2, 10))
    ctk.CTkButton(botones, text=t("Cerrar"), width=110, command=win.destroy).pack(side="left", padx=5)
    if impresora_usb():
        ctk.CTkButton(botones, text=t("Imprimir"), width=110, fg_color="#2e8b57", hover_color="#236b43",
                      command=lambda: enviar_a_impresora(texto, parent, titulo, mostrar_si_falla=False)
                      ).pack(side="left", padx=5)
    papel = ctk.CTkFrame(win, fg_color="transparent")
    papel.pack(side="top", fill="both", expand=True, padx=10, pady=(10, 4))
    crear_papel(papel, texto)


def ventana_ticket(parent, venta_id):
    ventana_texto(parent, f"Ticket #{venta_id}", ticket_texto(venta_id))


def enviar_a_impresora(texto, parent, titulo, mostrar_si_falla=True):
    """Imprime en la impresora USB si está configurada; si no (o si falla) lo muestra en pantalla."""
    ids = impresora_usb()
    if ids:
        try:
            from escpos.printer import Usb
            p = Usb(*ids)
            p.text(texto + "\n\n")
            p.cut()
            return True
        except Exception as e:
            messagebox.showwarning(t("Impresora"), t("No se pudo imprimir: {e}\nSe muestra en pantalla.").format(e=e))
    if mostrar_si_falla:
        ventana_texto(parent, titulo, texto)
    return False


def imprimir_ticket(venta_id, parent):
    texto = ticket_texto(venta_id)
    os.makedirs(CARPETA_TICKETS, exist_ok=True)
    with open(os.path.join(CARPETA_TICKETS, f"ticket_{venta_id}.txt"), "w", encoding="utf-8") as f:
        f.write(texto)
    enviar_a_impresora(texto, parent, f"Ticket #{venta_id}")


def abrir_carpeta(ruta):
    """Abre la carpeta del archivo (solo Windows; en otros sistemas no hace nada)."""
    try:
        if os.name == "nt":
            subprocess.Popen(f'explorer /select,"{os.path.abspath(ruta)}"')
    except Exception:
        pass


def respaldar_db():
    """Copia de seguridad de la base de datos (una por cada cierre de día, en la carpeta «respaldos»)."""
    try:
        os.makedirs(CARPETA_RESPALDOS, exist_ok=True)
        destino = os.path.join(CARPETA_RESPALDOS, f"pos_{datetime.datetime.now():%Y-%m-%d_%H%M}.db")
        with conectar() as origen, sqlite3.connect(destino) as copia:
            origen.backup(copia)
        copias = sorted(f for f in os.listdir(CARPETA_RESPALDOS) if f.endswith(".db"))
        for viejo in copias[:-30]:        # conserva solo las 30 últimas
            os.remove(os.path.join(CARPETA_RESPALDOS, viejo))
    except Exception:
        pass


# --------------------------- EXPORTAR CIERRES ---------------------------
def num_csv(x):
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def exportar_csv(venta_ids, ruta):
    """CSV con ';' y UTF-8 con BOM: se abre directo en Excel en español."""
    os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
    resumen, total = {}, 0.0
    with conectar() as c, open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Ticket", "Fecha", "Producto", "Cantidad", "Precio", "Importe", "Incluye"])
        for vid in venta_ids:
            fecha, tt = c.execute("SELECT fecha, total FROM ventas WHERE id=?", (vid,)).fetchone()
            total += tt
            for nombre, precio, cant, extra in lineas_venta(vid):
                incluye = " + ".join(contenido_lineas(extra, cant))
                w.writerow([vid, fecha, nombre, cant, num_csv(precio), num_csv(precio * cant), incluye])
                r = resumen.setdefault(nombre, [0, 0.0])
                r[0] += cant
                r[1] += precio * cant
        w.writerow([])
        w.writerow(["TOTAL VENTAS", "", "", "", "", num_csv(total)])
        w.writerow(["Cantidad de ventas", len(venta_ids)])
        w.writerow([])
        w.writerow(["RESUMEN POR PRODUCTO", "", "", "Cantidad", "", "Importe"])
        for nombre, (cant, imp) in sorted(resumen.items(), key=lambda kv: -kv[1][0]):
            w.writerow([nombre, "", "", cant, "", num_csv(imp)])


# ------------------------------ APLICACIÓN ------------------------------
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"POS - {CFG['nombre_negocio']}")
        self.geometry("1250x720")
        self.minsize(1100, 640)
        self.pedido = {}          # clave -> [nombre, precio, cantidad, codigo, extra]
        self.linea_activa = None  # clave de la línea del pedido que se está editando
        self.menu_items = []      # contenido del menú en edición: [[codigo, variante, cantidad], ...]
        self.menu_sucio = False   # ¿el menú que se está editando tiene cambios sin guardar?
        self.menu_actual = None   # código del menú cargado en el formulario (None = menú nuevo)
        self._ignorar_sel = False
        self._aviso_id = None
        self.seccion_actual = TODAS
        self.contenedor = None
        self.construir_ui()
        self.protocol("WM_DELETE_WINDOW", self.al_salir)
        self.bind("<F12>", self.atajo_cobrar)

    def al_salir(self):
        if self.pedido and not messagebox.askyesno(t("Salir"), t("Hay un pedido sin cobrar.\n¿Salir de todos modos?")):
            return
        self.destroy()

    def configurar_estilo(self):
        st = ttk.Style()
        if CFG["idioma"] == "zh":
            st.configure("Treeview", font=("Microsoft YaHei", 10), rowheight=28)
            st.configure("Treeview.Heading", font=("Microsoft YaHei", 10, "bold"))
        else:
            st.configure("Treeview", font="TkDefaultFont", rowheight=26)
            st.configure("Treeview.Heading", font="TkHeadingFont")

    def construir_ui(self):
        """Arma todas las pestañas (también se usa al cambiar de idioma)."""
        if self.contenedor is not None:
            self.contenedor.destroy()
        self.configurar_estilo()
        self.linea_activa = None
        self.menu_sucio = False
        self.menu_actual = None
        self.contenedor = ctk.CTkFrame(self, fg_color="transparent")
        self.contenedor.pack(fill="both", expand=True)

        barra = ctk.CTkFrame(self.contenedor, fg_color="transparent")
        barra.pack(fill="x", padx=12, pady=(6, 0))
        self.sel_idioma = ctk.CTkSegmentedButton(barra, values=["Español", "中文"],
                                                 command=self.cambiar_idioma)
        self.sel_idioma.set("中文" if CFG["idioma"] == "zh" else "Español")
        self.sel_idioma.pack(side="right")
        ctk.CTkLabel(barra, text="Idioma / 语言", font=fuente(13)).pack(side="right", padx=8)

        # barra de avisos al pie: confirma lo que se acaba de hacer ("Producto guardado", etc.)
        self.lbl_estado = ctk.CTkLabel(self.contenedor, text="", anchor="w", font=fuente(14, True))
        self.lbl_estado.pack(side="bottom", fill="x", padx=16, pady=(0, 4))

        self.tabs = ctk.CTkTabview(self.contenedor, command=self.al_cambiar_tab)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.tab_venta = self.tabs.add(t("Venta"))
        self.tab_prod = self.tabs.add(t("Productos"))
        self.tab_menu = self.tabs.add(t("Menús"))
        self.tab_secc = self.tabs.add(t("Secciones"))
        self.tab_rep = self.tabs.add(t("Reporte del día"))
        self.tab_cie = self.tabs.add(t("Cierres"))
        self.tab_cfg = self.tabs.add(t("Configuración"))

        self.construir_venta()
        self.construir_productos()
        self.construir_menus()
        self.construir_secciones()
        self.construir_reporte()
        self.construir_cierres()
        self.construir_config()
        self.refrescar_todo()
        self.after(300, self.busqueda.focus_set)

    def al_cambiar_tab(self):
        if self.tabs.get() == t("Venta"):
            self.after(50, self.busqueda.focus_set)

    def aviso(self, texto, error=False):
        """Mensaje breve al pie de la ventana (verde = hecho, rojo = problema)."""
        try:
            self.lbl_estado.configure(text=("✖  " if error else "✔  ") + texto,
                                      text_color="#b22222" if error else "#2e8b57")
            if self._aviso_id:
                self.after_cancel(self._aviso_id)
            self._aviso_id = self.after(5000, self._borrar_aviso)
        except Exception:
            pass

    def _borrar_aviso(self):
        try:
            self.lbl_estado.configure(text="")
        except Exception:
            pass

    def cambiar_idioma(self, valor):
        nuevo = "zh" if valor == "中文" else "es"
        if nuevo == CFG["idioma"]:
            return

        def aplicar():
            guardar_config({"idioma": nuevo})
            self.construir_ui()
        self.after(50, aplicar)

    def refrescar_todo(self):
        """Se llama cuando cambian secciones, productos o configuración."""
        self.construir_botones_secciones()
        self.menu_secc.configure(values=[sin_secc()] + secciones())
        self.refrescar_catalogo()
        self.refrescar_pedido()
        self.refrescar_productos()
        self.refrescar_menus()
        self.refrescar_secciones()
        self.refrescar_reporte()
        self.refrescar_cierres()
        self.sync_botones()

    def sync_botones(self):
        """Los botones que necesitan algo seleccionado (o un pedido) se apagan mientras no se puede usar."""
        def on(boton, cond):
            boton.configure(state="normal" if cond else "disabled")
        hay_pedido = bool(self.pedido)
        on(self.btn_add, bool(self.tree_cat.selection()))
        on(self.btn_quitar, bool(self.tree_ped.selection()))
        on(self.btn_vaciar, hay_pedido)
        on(self.btn_cobrar, hay_pedido)
        for b in (self.btn_menos, self.btn_mas):
            on(b, self.linea_activa in self.pedido)
        # productos
        edit = self.tree_prod.selection()
        on(self.btn_prod_elim, bool(edit))
        self.btn_prod_guardar.configure(text=t("Guardar cambios") if edit else t("Agregar producto"))
        self.lbl_cod_prod.configure(text=t("Código (no se puede cambiar)") if edit else t("Código (vacío = automático)"))
        self.lbl_modo_prod.configure(
            text=(t("Editando: {n}").format(n=self.campos["nombre"].get()) if edit else t("Producto nuevo")),
            text_color=AZUL if edit else GRIS)
        # menús
        on(self.btn_menu_elim, self.menu_actual is not None)
        on(self.btn_menu_venta, self.menu_actual is not None)
        on(self.btn_menu_quitar, bool(self.tree_mc.selection()))
        self.actualizar_modo_menu()
        # secciones
        on(self.btn_secc_ren, bool(self.tree_secc.selection()))
        on(self.btn_secc_elim, bool(self.tree_secc.selection()))
        # reporte y cierres
        on(self.btn_reimprimir, bool(self.tree_rep.selection()))
        on(self.btn_anular, bool(self.tree_rep.selection()))
        on(self.btn_cerrar_dia, bool(self.tree_rep.get_children()))
        on(self.btn_exportar, bool(self.tree_cie.selection()))
        on(self.btn_elim_cierre, bool(self.tree_cie.selection()))
        on(self.btn_ver_ticket, bool(self.tree_cie_v.selection()))

    def crear_tabla(self, padre, cols, titulos, anchos, alto=None):
        marco = ctk.CTkFrame(padre, fg_color="transparent")
        marco.pack(fill="both", expand=True, padx=10, pady=8)
        extra = {"height": alto} if alto else {}
        tree = ttk.Treeview(marco, columns=cols, show="headings", selectmode="browse", **extra)
        for c, ti, a in zip(cols, titulos, anchos):
            numerica = c in ("precio", "importe", "total", "cant", "n", "i", "c")   # números a la derecha
            tree.heading(c, text=ti, anchor="e" if numerica else "w")
            tree.column(c, width=a, anchor="e" if numerica else "w", stretch=not numerica)
        sb = ttk.Scrollbar(marco, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tree.bind("<<TreeviewSelect>>", lambda e=None: self.sync_botones(), add="+")
        return tree

    @staticmethod
    def soltar_en_vacio(tree, limpiar):
        """Clic en la zona vacía de la tabla, o tecla Esc = deseleccionar."""
        def al_clic(e):
            if tree.identify_region(e.x, e.y) == "nothing":
                limpiar()
        tree.bind("<Button-1>", al_clic, add="+")
        tree.bind("<Escape>", lambda e: limpiar(), add="+")

    @staticmethod
    def poner(entry, valor):
        """Escribe un valor en un recuadro aunque esté bloqueado."""
        estado = entry.cget("state")
        entry.configure(state="normal")
        entry.delete(0, "end")
        entry.insert(0, valor)
        entry.configure(state=estado)

    # ----------------------------- VENTA -----------------------------
    def construir_venta(self):
        tab = self.tab_venta
        tab.grid_columnconfigure(0, weight=2)
        tab.grid_columnconfigure(1, weight=3)
        tab.grid_rowconfigure(0, weight=1)

        izq = ctk.CTkFrame(tab)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        ctk.CTkLabel(izq, text=t("1. Busca o elige un producto"), font=fuente(15, True)).pack(pady=(10, 2))
        fila_b = ctk.CTkFrame(izq, fg_color="transparent")
        fila_b.pack(fill="x", padx=10)
        self.busqueda = ctk.CTkEntry(fila_b, font=fuente(16), height=38,
                                     placeholder_text=t("Nombre, código o sección…  (Enter = agregar)"))
        self.busqueda.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(fila_b, text="✕", width=38, height=38, fg_color=GRIS,
                      command=self.limpiar_busqueda).pack(side="left", padx=(6, 0))
        self.busqueda.bind("<KeyRelease>", lambda e: self.refrescar_catalogo())
        self.busqueda.bind("<Return>", self.agregar_desde_busqueda)
        self.busqueda.bind("<Escape>", lambda e: self.limpiar_busqueda())

        self.frame_secc = ctk.CTkFrame(izq, fg_color="transparent")
        self.frame_secc.pack(fill="x", padx=7, pady=(8, 0))

        self.tree_cat = self.crear_tabla(izq, ("codigo", "nombre", "precio"),
                                         (t("Código"), t("Producto"), t("Precio")), (70, 200, 80))
        self.tree_cat.bind("<Double-1>", lambda e: self.agregar_seleccion_catalogo())
        self.tree_cat.bind("<Return>", lambda e: self.agregar_seleccion_catalogo())
        fila_add = ctk.CTkFrame(izq, fg_color="transparent")
        fila_add.pack(fill="x", padx=10, pady=(0, 8))
        self.btn_add = ctk.CTkButton(fila_add, text=t("Agregar al pedido →"), height=36, command=self.agregar_seleccion_catalogo)
        self.btn_add.pack(side="left")
        ctk.CTkLabel(fila_add, text=t("(o doble clic en el producto)"), text_color=GRIS).pack(side="left", padx=10)

        der = ctk.CTkFrame(tab)
        der.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        ctk.CTkLabel(der, text=t("2. Pedido actual"), font=fuente(16, True)).pack(pady=(10, 0))
        self.tree_ped = self.crear_tabla(der, ("codigo", "nombre", "precio", "cant", "importe"),
                                         (t("Código"), t("Producto"), t("Precio"), t("Cant."), t("Importe")),
                                         (70, 220, 80, 60, 90))
        self.tree_ped.bind("<<TreeviewSelect>>", self.al_elegir_linea, add="+")
        self.tree_ped.bind("<Delete>", lambda e: self.quitar_linea())
        self.soltar_en_vacio(self.tree_ped, lambda: self.tree_ped.selection_remove(self.tree_ped.selection()))
        # mensaje que se ve mientras el pedido está vacío
        self.lbl_vacio = ctk.CTkLabel(self.tree_ped.master, text=t("Todavía no hay productos en el pedido.\nBusca uno a la izquierda y pulsa Enter."),
                                      text_color=GRIS, font=fuente(14), fg_color="white")
        self.lbl_incluye = ctk.CTkLabel(der, text="", text_color="#4a4a4a", wraplength=560, justify="left", anchor="w")
        self.lbl_incluye.pack(fill="x", padx=14)

        fila = ctk.CTkFrame(der, fg_color="transparent")
        fila.pack(fill="x", padx=12, pady=(4, 2))
        ctk.CTkLabel(fila, text=t("Cantidad:"), font=fuente(15, True)).pack(side="left", padx=(0, 6))
        self.btn_menos = ctk.CTkButton(fila, text="−", width=38, height=40, font=fuente(20, True),
                                       command=lambda: self.cambiar_cantidad(-1))
        self.btn_menos.pack(side="left")
        self.cant_ped = ctk.CTkEntry(fila, width=70, height=40, font=fuente(20), justify="center")
        self.cant_ped.pack(side="left", padx=4)
        self.cant_ped.bind("<KeyRelease>", self.cantidad_en_vivo)
        self.cant_ped.bind("<Return>", self.cantidad_enter)
        self.btn_mas = ctk.CTkButton(fila, text="+", width=38, height=40, font=fuente(20, True),
                                     command=lambda: self.cambiar_cantidad(1))
        self.btn_mas.pack(side="left")
        ctk.CTkLabel(fila, text=t("o escribe el número y Enter (0 = quitar)"), text_color=GRIS).pack(side="left", padx=10)
        self.btn_vaciar = ctk.CTkButton(fila, text=t("Vaciar"), width=90, height=36, fg_color=GRIS,
                                        command=lambda: self.vaciar_pedido(confirmar=True))
        self.btn_vaciar.pack(side="right")
        self.btn_quitar = ctk.CTkButton(fila, text=t("Quitar"), width=90, height=36, fg_color="#b22222",
                                        hover_color="#8b1a1a", command=self.quitar_linea)
        self.btn_quitar.pack(side="right", padx=6)

        self.lbl_sub = ctk.CTkLabel(der, text="", font=fuente(15))
        self.lbl_imp = ctk.CTkLabel(der, text="", font=fuente(15))
        self.lbl_tot = ctk.CTkLabel(der, text="", font=fuente(30, True))
        self.lbl_sub.pack(anchor="e", padx=20)
        self.lbl_imp.pack(anchor="e", padx=20)
        self.lbl_tot.pack(anchor="e", padx=20, pady=4)
        self.btn_cobrar = ctk.CTkButton(der, text=t("COBRAR E IMPRIMIR") + "   (F12)", height=52, font=fuente(18, True),
                                        fg_color="#2e8b57", hover_color="#236b43", command=self.cobrar)
        self.btn_cobrar.pack(fill="x", padx=20, pady=(4, 12))

    def construir_botones_secciones(self):
        for w in self.frame_secc.winfo_children():
            w.destroy()
        nombres = [TODAS, MENUS] + secciones()
        if self.seccion_actual not in nombres:
            self.seccion_actual = TODAS
        self.botones_secc = {}
        for i, n in enumerate(nombres):
            etiqueta = t("Todas") if n == TODAS else t("Menús") if n == MENUS else n
            b = ctk.CTkButton(self.frame_secc, text=etiqueta, height=34,
                              command=lambda n=n: self.elegir_seccion(n))
            b.grid(row=i // 3, column=i % 3, padx=3, pady=3, sticky="ew")
            self.botones_secc[n] = b
        for col in range(3):
            self.frame_secc.grid_columnconfigure(col, weight=1)
        self.marcar_seccion()

    def marcar_seccion(self):
        for n, b in self.botones_secc.items():
            b.configure(fg_color=AZUL if n == self.seccion_actual else GRIS)

    def elegir_seccion(self, nombre):
        self.seccion_actual = nombre
        self.marcar_seccion()
        self.refrescar_catalogo()

    def refrescar_catalogo(self):
        sec = self.seccion_actual
        filas = buscar_productos(self.busqueda.get(),
                                 seccion=None if sec in (TODAS, MENUS) else sec,
                                 solo_menus=True if sec == MENUS else None)
        self.tree_cat.delete(*self.tree_cat.get_children())
        for cod, nom, pre, *_ in filas:
            self.tree_cat.insert("", "end", iid=cod, values=(cod, nom, fmt(pre)))

    def limpiar_busqueda(self):
        self.busqueda.delete(0, "end")
        self.refrescar_catalogo()
        self.busqueda.focus_set()

    def agregar_desde_busqueda(self, event=None):
        texto = self.busqueda.get().strip()
        if not texto:
            return
        exacto = next((c for c in nombres_productos() if c.casefold() == texto.casefold()), None)
        if exacto:
            codigo = exacto
        else:
            hijos = self.tree_cat.get_children()
            if not hijos:
                self.aviso(t("No hay productos que coincidan."), error=True)
                return
            if len(hijos) > 1:  # varias coincidencias: elegir con el teclado en la lista
                self.tree_cat.selection_set(hijos[0])
                self.tree_cat.focus(hijos[0])
                self.tree_cat.focus_set()
                return
            codigo = hijos[0]
        self.agregar_codigo(codigo)

    def agregar_seleccion_catalogo(self):
        sel = self.tree_cat.selection()
        if sel:
            self.agregar_codigo(sel[0])

    def agregar_codigo(self, codigo):
        """Agrega 1 unidad (preguntando la variante si el producto tiene) y deja el cursor en la cantidad."""
        variante = self.elegir_variante(codigo)
        if variante is None:      # canceló
            return
        self.busqueda.delete(0, "end")
        self.refrescar_catalogo()
        self.agregar(codigo, 1, variante)

    def elegir_variante(self, codigo):
        """False = normal, True = variante, None = canceló. Sin variante definida devuelve False sin preguntar."""
        with conectar() as c:
            p = c.execute("SELECT nombre, precio, var_nombre, var_precio, es_menu FROM productos WHERE codigo=?",
                          (codigo,)).fetchone()
        if not p or p[4] or not p[2] or p[3] is None:
            return False
        resultado = {"v": None}
        win = ctk.CTkToplevel(self)
        win.title(t("Elegir opción"))
        x, y = self.winfo_rootx() + self.winfo_width() // 2 - 230, self.winfo_rooty() + 200
        win.geometry(f"460x230+{max(x, 0)}+{max(y, 0)}")
        win.after(150, lambda: (win.lift(), win.focus()))

        def elegir(valor):
            resultado["v"] = valor
            win.destroy()
        ctk.CTkLabel(win, text=f"{p[0]}\n{t('¿Cuál quieres agregar?')}", font=fuente(16, True)).pack(pady=(16, 10))
        fila = ctk.CTkFrame(win, fg_color="transparent")
        fila.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        ctk.CTkButton(fila, text=f"{p[0]}\n{money(p[1])}", font=fuente(16, True),
                      command=lambda: elegir(False)).pack(side="left", fill="both", expand=True, padx=6)
        ctk.CTkButton(fila, text=f"{p[2]}\n{money(p[3])}", font=fuente(16, True), fg_color="#d9822b",
                      hover_color="#b36a20", command=lambda: elegir(True)).pack(side="left", fill="both",
                                                                                   expand=True, padx=6)
        ctk.CTkLabel(win, text=t("Teclado: 1 = primera · 2 = segunda · Esc = cancelar"), text_color=GRIS).pack(pady=(0, 8))
        win.bind("1", lambda e: elegir(False))
        win.bind("2", lambda e: elegir(True))
        win.bind("<Escape>", lambda e: win.destroy())

        def fijar_modal():
            try:
                win.grab_set()
                win.focus_force()
            except Exception:
                pass
        win.after(250, fijar_modal)
        self.wait_window(win)
        return resultado["v"]

    def agregar(self, codigo, cantidad=1, variante=False):
        clave = codigo + ("|v" if variante else "")
        if clave in self.pedido:
            self.pedido[clave][2] += cantidad
        else:
            with conectar() as c:
                p = c.execute("SELECT nombre, precio, var_nombre, var_precio FROM productos WHERE codigo=?",
                              (codigo,)).fetchone()
            if not p:
                return
            nombre, precio = p[0], p[1]
            if variante:
                nombre, precio = f"{p[0]} ({p[2]})", p[3]
            extra = "\n".join(f"{q} x {n}" for _, _, n, q in componentes_de(codigo))
            self.pedido[clave] = [nombre, precio, cantidad, codigo, extra]
        self.refrescar_pedido()
        self.seleccionar_linea(clave)

    # --- cantidad de la línea seleccionada (botones − / + o escribiendo el número) ---
    def seleccionar_linea(self, clave):
        self.linea_activa = clave
        self.tree_ped.selection_set(clave)
        self.tree_ped.see(clave)
        self.mostrar_cantidad()

    def al_elegir_linea(self, event=None):
        sel = self.tree_ped.selection()
        if sel and sel[0] in self.pedido:
            self.linea_activa = sel[0]
            self.mostrar_cantidad()

    def mostrar_cantidad(self):
        if self.linea_activa not in self.pedido:
            return
        self.cant_ped.delete(0, "end")
        self.cant_ped.insert(0, str(self.pedido[self.linea_activa][2]))
        self.mostrar_incluye()
        # con un pequeño retraso, para que la tabla no le quite el cursor al recuadro
        self.after(80, self.foco_cantidad)

    def mostrar_incluye(self):
        """Bajo el pedido: lo que incluye el menú seleccionado (es lo mismo que saldrá en el ticket)."""
        p = self.pedido.get(self.linea_activa)
        texto, color = "", "#4a4a4a"
        if p:
            lineas = contenido_lineas(p[4], p[2])
            if lineas:
                texto = t("Incluye: ") + "   ·   ".join(lineas)
            else:
                with conectar() as c:
                    es_menu = c.execute("SELECT es_menu FROM productos WHERE codigo=?", (p[3],)).fetchone()
                if es_menu and es_menu[0]:
                    texto, color = t("⚠ Este menú no tiene contenido: agrégalo en la pestaña «Menús» para que salga en el ticket."), "#c0661a"
        self.lbl_incluye.configure(text=texto, text_color=color)

    def foco_cantidad(self):
        self.cant_ped.focus_set()
        self.cant_ped.select_range(0, "end")

    def cambiar_cantidad(self, delta):
        clave = self.linea_activa
        if clave not in self.pedido:
            return
        self.pedido[clave][2] = max(1, self.pedido[clave][2] + delta)
        self.refrescar_pedido()
        self.seleccionar_linea(clave)

    def cantidad_en_vivo(self, event=None):
        """Mientras escribes el número, la línea y el total se actualizan solos."""
        if event is not None and event.keysym in ("Return", "KP_Enter", "Tab"):
            return
        clave = self.linea_activa
        if clave not in self.pedido:
            return
        txt = self.cant_ped.get().strip()
        if txt.isdigit() and int(txt) > 0:
            self.pedido[clave][2] = int(txt)
            nom, pre, cant, cod, _ = self.pedido[clave]
            self.tree_ped.item(clave, values=(cod, nom, fmt(pre), cant, fmt(pre * cant)))
            self.refrescar_totales()
            self.mostrar_incluye()

    def cantidad_enter(self, event=None):
        clave = self.linea_activa
        if clave in self.pedido:
            txt = self.cant_ped.get().strip()
            if not txt.isdigit():
                self.aviso(t("La cantidad debe ser un número entero."), error=True)
                return
            n = int(txt)
            if n == 0:   # 0 = quitar la línea
                del self.pedido[clave]
                self.linea_activa = None
                self.cant_ped.delete(0, "end")
            else:
                self.pedido[clave][2] = n
            self.refrescar_pedido()
        self.busqueda.focus_set()

    def quitar_linea(self):
        sel = self.tree_ped.selection()
        if sel and sel[0] in self.pedido:
            del self.pedido[sel[0]]
            self.linea_activa = None
            self.cant_ped.delete(0, "end")
            self.refrescar_pedido()

    def vaciar_pedido(self, confirmar=False):
        if confirmar and self.pedido and not messagebox.askyesno(t("Vaciar"), t("¿Quitar todos los productos del pedido?")):
            return
        self.pedido.clear()
        self.linea_activa = None
        self.cant_ped.delete(0, "end")
        self.refrescar_pedido()

    def totales(self):
        return calcular_totales(sum(v[1] * v[2] for v in self.pedido.values()))

    def refrescar_totales(self):
        sub, imp, tot = self.totales()
        self.lbl_sub.configure(text=t("Neto: ") + money(sub))
        self.lbl_imp.configure(text=t("IVA incluido: ") + money(imp))
        self.lbl_tot.configure(text=t("TOTAL: ") + money(tot))

    def refrescar_pedido(self):
        self.tree_ped.delete(*self.tree_ped.get_children())
        for clave, (nom, pre, cant, cod, _) in self.pedido.items():
            self.tree_ped.insert("", "end", iid=clave,
                                 values=(cod, nom, fmt(pre), cant, fmt(pre * cant)))
        if self.pedido:
            self.lbl_vacio.place_forget()
        else:
            self.lbl_vacio.place(relx=0.5, rely=0.4, anchor="center")
        self.refrescar_totales()
        self.mostrar_incluye()
        self.sync_botones()

    def atajo_cobrar(self, event=None):
        if self.tabs.get() == t("Venta"):
            self.cobrar()

    def cobrar(self):
        if not self.pedido:
            self.aviso(t("El pedido está vacío."), error=True)
            return
        sub, imp, tot = self.totales()
        fecha = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with conectar() as c:
            cur = c.execute("INSERT INTO ventas (fecha, subtotal, impuesto, total) VALUES (?,?,?,?)",
                            (fecha, sub, imp, tot))
            venta_id = cur.lastrowid
            c.executemany("INSERT INTO detalle_venta (venta_id, codigo, nombre, precio, cantidad, extra) "
                          "VALUES (?,?,?,?,?,?)",
                          [(venta_id, v[3], v[0], v[1], v[2], v[4]) for v in self.pedido.values()])
        self.vaciar_pedido()
        self.aviso(t("Venta #{n} cobrada: {m}").format(n=venta_id, m=money(tot)))
        imprimir_ticket(venta_id, self)
        self.refrescar_reporte()
        self.refrescar_cierres()
        self.after(500, self.busqueda.focus_set)

    # --------------------------- PRODUCTOS ---------------------------
    def construir_productos(self):
        tab = self.tab_prod
        form = ctk.CTkFrame(tab)
        form.pack(fill="x", padx=5, pady=5)
        self.campos = {}
        self.lbl_cod_prod = ctk.CTkLabel(form, text=t("Código (vacío = automático)"))
        self.lbl_cod_prod.grid(row=0, column=0, padx=8, pady=(8, 0), sticky="w")
        for i, (clave, etiqueta, ancho) in enumerate((("codigo", None, 170), ("nombre", t("Nombre"), 250),
                                                      ("precio", t("Precio"), 90))):
            if etiqueta:
                ctk.CTkLabel(form, text=etiqueta).grid(row=0, column=i, padx=8, pady=(8, 0), sticky="w")
            e = ctk.CTkEntry(form, width=ancho)
            e.grid(row=1, column=i, padx=8, pady=(0, 8), sticky="w")
            e.bind("<Return>", lambda ev: self.guardar_producto())
            self.campos[clave] = e
        ctk.CTkLabel(form, text=t("Sección")).grid(row=0, column=3, padx=8, pady=(8, 0), sticky="w")
        self.menu_secc = ctk.CTkOptionMenu(form, width=170, values=[sin_secc()])
        self.menu_secc.grid(row=1, column=3, padx=8, pady=(0, 8))
        self.btn_prod_guardar = ctk.CTkButton(form, text=t("Agregar producto"), width=150, fg_color="#2e8b57",
                                              hover_color="#236b43", command=self.guardar_producto)
        self.btn_prod_guardar.grid(row=1, column=4, padx=6)
        ctk.CTkButton(form, text=t("Nuevo"), width=80, fg_color=GRIS, command=self.limpiar_form).grid(row=1, column=5, padx=6)
        self.btn_prod_elim = ctk.CTkButton(form, text=t("Eliminar"), width=90, fg_color="#b22222", hover_color="#8b1a1a",
                                           command=self.eliminar_producto)
        self.btn_prod_elim.grid(row=1, column=6, padx=6)

        # Variante (ej: colación "solo porción", sin arroz, con otro precio)
        ctk.CTkLabel(form, text=t("Variante (opcional)")).grid(row=2, column=0, padx=8, sticky="w")
        e = ctk.CTkEntry(form, width=170, placeholder_text=t("ej: Solo porción"))
        e.grid(row=3, column=0, padx=8, pady=(0, 8), sticky="w")
        e.bind("<Return>", lambda ev: self.guardar_producto())
        self.campos["var_nombre"] = e
        ctk.CTkLabel(form, text=t("Precio variante")).grid(row=2, column=1, padx=8, sticky="w")
        e = ctk.CTkEntry(form, width=110)
        e.grid(row=3, column=1, padx=8, pady=(0, 8), sticky="w")
        e.bind("<Return>", lambda ev: self.guardar_producto())
        self.campos["var_precio"] = e
        self.lbl_modo_prod = ctk.CTkLabel(form, text="", font=fuente(14, True))
        self.lbl_modo_prod.grid(row=3, column=3, columnspan=4, padx=8, pady=(0, 8), sticky="w")
        ctk.CTkLabel(form, text=t("Variante = otra versión del mismo producto con otro precio (ej. colación «Solo porción»). "
                                  "Al vender, el programa preguntará cuál agregar."),
                     text_color=GRIS).grid(row=4, column=0, columnspan=7, padx=8, pady=(0, 8), sticky="w")

        ctk.CTkLabel(tab, text=t("Para cambiar un precio: haz clic en el producto de la tabla, edita el precio y pulsa «Guardar cambios». "
                                 "Clic en zona vacía o Esc = producto nuevo."), text_color=GRIS).pack()
        ctk.CTkLabel(tab, text=t("Los menús (con contenido) se crean en la pestaña «Menús»."),
                     text_color=GRIS).pack()
        self.filtro_prod = ctk.CTkEntry(tab, placeholder_text=t("Buscar por nombre, código, sección o variante…"),
                                        width=380)
        self.filtro_prod.pack(anchor="w", padx=15, pady=(6, 0))
        self.filtro_prod.bind("<KeyRelease>", lambda e: self.refrescar_productos())
        self.tree_prod = self.crear_tabla(tab, ("codigo", "nombre", "precio", "seccion", "variante"),
                                          (t("Código"), t("Nombre"), t("Precio"), t("Sección"), t("Variante")),
                                          (90, 260, 90, 150, 240))
        self.tree_prod.bind("<<TreeviewSelect>>", self.cargar_en_form, add="+")
        self.soltar_en_vacio(self.tree_prod, self.limpiar_form)

    def refrescar_productos(self):
        previo = self.tree_prod.selection()
        self.tree_prod.delete(*self.tree_prod.get_children())
        for cod, nom, pre, cat, vn, vp, _ in buscar_productos(self.filtro_prod.get(), solo_menus=False,
                                                              orden="codigo"):
            var = f"{vn}: {fmt(vp)}" if vn and vp is not None else ""
            self.tree_prod.insert("", "end", iid=cod, values=(cod, nom, fmt(pre), cat or sin_secc(), var))
        if previo and self.tree_prod.exists(previo[0]):
            self.tree_prod.selection_set(previo[0])
        elif previo:
            self.limpiar_form()

    def cargar_en_form(self, event=None):
        sel = self.tree_prod.selection()
        if not sel:
            return
        with conectar() as c:
            fila = c.execute("SELECT codigo, nombre, precio, categoria, var_nombre, var_precio "
                             "FROM productos WHERE codigo=?", (sel[0],)).fetchone()
        if not fila:
            return
        cod, nom, pre, cat, vn, vp = fila
        for clave, v in (("codigo", cod), ("nombre", nom), ("precio", plain(pre)),
                         ("var_nombre", vn or ""), ("var_precio", plain(vp) if vp is not None else "")):
            self.poner(self.campos[clave], v)
        self.campos["codigo"].configure(state="disabled")   # el código identifica al producto: no se cambia
        self.menu_secc.set(cat if cat in secciones() else sin_secc())
        self.sync_botones()

    def limpiar_form(self):
        self.campos["codigo"].configure(state="normal")
        for e in self.campos.values():
            e.delete(0, "end")
        self.menu_secc.set(sin_secc())
        self.tree_prod.selection_remove(self.tree_prod.selection())
        self.sync_botones()

    def guardar_producto(self):
        sel = self.tree_prod.selection()
        editando = sel[0] if sel else None
        cod = editando or self.campos["codigo"].get().strip()
        nom = self.campos["nombre"].get().strip()
        cat = self.menu_secc.get()
        cat = "" if cat == sin_secc() else cat
        try:
            precio = parse_num(self.campos["precio"].get())
            if precio < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(t("Error"), t("El precio debe ser un número válido."))
            self.campos["precio"].focus_set()
            return
        if not nom:
            messagebox.showerror(t("Error"), t("El nombre es obligatorio."))
            self.campos["nombre"].focus_set()
            return
        vn = self.campos["var_nombre"].get().strip()
        vp_txt = self.campos["var_precio"].get().strip()
        vp = None
        if vn or vp_txt:
            if not (vn and vp_txt):
                messagebox.showerror(t("Error"), t("Para la variante escribe nombre y precio (o deja ambos vacíos)."))
                return
            try:
                vp = parse_num(vp_txt)
                if vp < 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror(t("Error"), t("El precio de la variante debe ser un número válido."))
                return
        if not cod:
            cod = siguiente_codigo()
        with conectar() as c:
            ex = c.execute("SELECT nombre, es_menu FROM productos WHERE codigo=?", (cod,)).fetchone()
            if ex and not editando:     # evita pisar sin querer un producto que ya existe
                messagebox.showerror(t("Error"), t("Ya existe «{n}» con el código {c}.\nUsa otro código, o haz clic en él en la tabla para editarlo.").format(n=ex[0], c=cod))
                return
            if ex and ex[1]:
                messagebox.showerror(t("Error"), t("Ese código ya pertenece a un menú."))
                return
            c.execute("INSERT INTO productos (codigo, nombre, precio, categoria, var_nombre, var_precio) "
                      "VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT(codigo) DO UPDATE SET nombre=excluded.nombre, "
                      "precio=excluded.precio, categoria=excluded.categoria, "
                      "var_nombre=excluded.var_nombre, var_precio=excluded.var_precio",
                      (cod, nom, precio, cat, vn, vp))
        self.limpiar_form()
        self.refrescar_todo()
        self.aviso(t("Producto guardado: {n}").format(n=nom))
        self.campos["nombre"].focus_set()

    def eliminar_producto(self):
        sel = self.tree_prod.selection()
        if not sel:
            self.aviso(t("Selecciona un producto de la tabla."), error=True)
            return
        cod = sel[0]
        with conectar() as c:
            nom = c.execute("SELECT nombre FROM productos WHERE codigo=?", (cod,)).fetchone()
            en_menus = c.execute("SELECT COUNT(DISTINCT menu) FROM menu_items WHERE item=?", (cod,)).fetchone()[0]
        texto = t("¿Eliminar el producto {cod} ({n})? Las ventas pasadas no se afectan.").format(cod=cod, n=nom[0] if nom else "")
        if en_menus:
            texto += "\n" + t("También se quitará de {k} menú(s) donde está incluido.").format(k=en_menus)
        if messagebox.askyesno(t("Eliminar"), texto):
            with conectar() as c:
                c.execute("DELETE FROM productos WHERE codigo=?", (cod,))
                c.execute("DELETE FROM menu_items WHERE menu=? OR item=?", (cod, cod))
            self.limpiar_form()
            self.refrescar_todo()
            self.aviso(t("Producto eliminado."))

    # ------------------------------ MENÚS ------------------------------
    def construir_menus(self):
        """Pestaña Menús:  [lista de menús] | [datos y contenido del menú] | [buscador para agregar productos]"""
        tab = self.tab_menu
        tab.grid_columnconfigure(0, weight=2)
        tab.grid_columnconfigure(1, weight=3)
        tab.grid_columnconfigure(2, weight=3)
        tab.grid_rowconfigure(0, weight=1)
        izq, med, der = ctk.CTkFrame(tab), ctk.CTkFrame(tab), ctk.CTkFrame(tab)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        med.grid(row=0, column=1, sticky="nsew", padx=4)
        der.grid(row=0, column=2, sticky="nsew", padx=(4, 0))

        # --- lista de menús guardados ---
        ctk.CTkLabel(izq, text=t("Mis menús"), font=fuente(15, True)).pack(pady=(10, 2))
        self.filtro_menu = ctk.CTkEntry(izq, placeholder_text=t("Buscar menú…"))
        self.filtro_menu.pack(fill="x", padx=10)
        self.filtro_menu.bind("<KeyRelease>", lambda e: self.refrescar_menus())
        self.tree_menu = self.crear_tabla(izq, ("codigo", "nombre", "precio", "cont"),
                                          (t("Código"), t("Menú"), t("Precio"), t("Contenido")), (50, 120, 65, 70))
        self.tree_menu.tag_configure("vacio", foreground="#c0661a")
        self.tree_menu.bind("<<TreeviewSelect>>", self.cargar_menu, add="+")
        self.soltar_en_vacio(self.tree_menu, lambda: self.limpiar_menu(preguntar=True))
        ctk.CTkLabel(izq, text=t("Haz clic en un menú para verlo o editarlo."), text_color=GRIS,
                     wraplength=300).pack(pady=(0, 8))

        # --- datos del menú y su contenido ---
        ctk.CTkLabel(med, text=t("Menú"), font=fuente(15, True)).pack(pady=(10, 0))
        self.lbl_modo_menu = ctk.CTkLabel(med, text="", font=fuente(13, True))
        self.lbl_modo_menu.pack()
        form = ctk.CTkFrame(med, fg_color="transparent")
        form.pack(fill="x", padx=8)
        self.campos_menu = {}

        def campo(clave, etiqueta, fila, col, ancho):
            lbl = ctk.CTkLabel(form, text=etiqueta)
            lbl.grid(row=fila, column=col, padx=6, pady=(6, 0), sticky="w")
            e = ctk.CTkEntry(form, width=ancho)
            e.grid(row=fila + 1, column=col, padx=6, sticky="w")
            e.bind("<KeyRelease>", lambda ev: self.marcar_sucio())
            self.campos_menu[clave] = e
            return lbl
        self.lbl_cod_menu = campo("codigo", t("Código (vacío = automático)"), 0, 0, 150)
        campo("nombre", t("Nombre"), 0, 1, 220)
        campo("precio", t("Precio del menú"), 2, 0, 110)
        ctk.CTkLabel(form, text=t("Sección")).grid(row=2, column=1, padx=6, pady=(6, 0), sticky="w")
        self.menu_secc_m = ctk.CTkOptionMenu(form, width=220, values=[sin_secc()],
                                             command=lambda v: self.marcar_sucio())
        self.menu_secc_m.grid(row=3, column=1, padx=6, sticky="w")
        ctk.CTkLabel(form, text=t("El precio lo pones tú; no se calcula solo."),
                     text_color=GRIS).grid(row=4, column=0, columnspan=2, padx=6, pady=(2, 0), sticky="w")

        ctk.CTkLabel(med, text=t("Lo que incluye el menú (esto sale en el ticket)"), font=fuente(14, True)).pack(pady=(10, 0))
        b1 = ctk.CTkFrame(med, fg_color="transparent")
        b1.pack(side="bottom", pady=(0, 8))
        ctk.CTkButton(b1, text=t("Guardar menú"), width=130, fg_color="#2e8b57", hover_color="#236b43",
                      command=self.guardar_menu).pack(side="left", padx=4)
        ctk.CTkButton(b1, text=t("Nuevo"), width=80, fg_color=GRIS,
                      command=lambda: self.limpiar_menu(preguntar=True)).pack(side="left", padx=4)
        self.btn_menu_elim = ctk.CTkButton(b1, text=t("Eliminar"), width=90, fg_color="#b22222", hover_color="#8b1a1a",
                                           command=self.eliminar_menu)
        self.btn_menu_elim.pack(side="left", padx=4)
        self.btn_menu_venta = ctk.CTkButton(med, text=t("Agregar a la venta"), height=40, font=fuente(15, True),
                                            command=self.menu_a_venta)
        self.btn_menu_venta.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        self.btn_menu_quitar = ctk.CTkButton(med, text=t("Quitar del menú"), width=150, fg_color="#b22222",
                                             hover_color="#8b1a1a", command=self.quitar_item_menu)
        self.btn_menu_quitar.pack(side="bottom", pady=(0, 6))
        self.tree_mc = self.crear_tabla(med, ("nombre", "tipo", "cant"),
                                        (t("Producto"), t("Tipo"), t("Cant.")), (190, 120, 50))
        self.tree_mc.bind("<Delete>", lambda e: self.quitar_item_menu())

        # --- buscador para agregar productos al menú ---
        ctk.CTkLabel(der, text=t("Agregar al menú"), font=fuente(15, True)).pack(pady=(10, 2))
        self.busc_item = ctk.CTkEntry(der, placeholder_text=t("Buscar producto…"), font=fuente(14), height=34)
        self.busc_item.pack(fill="x", padx=10)
        self.busc_item.bind("<KeyRelease>", lambda e: self.refrescar_picker())
        fila2 = ctk.CTkFrame(der, fg_color="transparent")
        fila2.pack(side="bottom", pady=(0, 8))
        ctk.CTkLabel(fila2, text=t("Cantidad:")).pack(side="left", padx=(0, 4))
        self.cant_item = ctk.CTkEntry(fila2, width=55, justify="center")
        self.cant_item.insert(0, "1")
        self.cant_item.pack(side="left")
        self.cant_item.bind("<Return>", lambda e: self.agregar_item_menu())
        ctk.CTkButton(fila2, text=t("Agregar al menú") + " →", width=150, command=self.agregar_item_menu).pack(side="left", padx=8)
        fila1 = ctk.CTkFrame(der, fg_color="transparent")
        fila1.pack(side="bottom", pady=(4, 6))
        ctk.CTkLabel(fila1, text=t("Tipo") + ":").pack(side="left", padx=(0, 4))
        self.tipo_item = ctk.CTkOptionMenu(fila1, width=200, values=[t("Normal")])
        self.tipo_item.pack(side="left")
        ctk.CTkLabel(der, text=t("Elige un producto, la cantidad (y el tipo si tiene variante) y pulsa «Agregar al menú» "
                                 "o haz doble clic. Si repites un producto, solo cambia su cantidad."),
                     text_color=GRIS, wraplength=420).pack(side="bottom")
        self.tree_pick = self.crear_tabla(der, ("codigo", "nombre", "seccion"),
                                          (t("Código"), t("Producto"), t("Sección")), (60, 190, 100))
        self.tree_pick.bind("<<TreeviewSelect>>", self.al_elegir_pick, add="+")
        self.tree_pick.bind("<Double-1>", lambda e: self.agregar_item_menu())
        self.limpiar_menu()

    def refrescar_menus(self):
        self.tree_menu.delete(*self.tree_menu.get_children())
        for cod, nom, pre, *_ in buscar_productos(self.filtro_menu.get(), solo_menus=True, orden="codigo"):
            n = len(componentes_de(cod))
            self.tree_menu.insert("", "end", iid=cod, tags=() if n else ("vacio",),
                                  values=(cod, nom, fmt(pre), t("{n} prod.").format(n=n) if n else t("⚠ vacío")))
        self.menu_secc_m.configure(values=[sin_secc()] + secciones())
        self.refrescar_picker()
        if self.menu_actual and self.tree_menu.exists(self.menu_actual):
            self.tree_menu.selection_set(self.menu_actual)

    def refrescar_picker(self):
        self.tree_pick.delete(*self.tree_pick.get_children())
        for cod, nom, _, cat, *_ in buscar_productos(self.busc_item.get(), solo_menus=False):
            self.tree_pick.insert("", "end", iid=cod, values=(cod, nom, cat or sin_secc()))

    def al_elegir_pick(self, event=None):
        """Si el producto tiene variante (porción), la ofrece como 'Tipo'."""
        sel = self.tree_pick.selection()
        vn = ""
        if sel:
            with conectar() as c:
                r = c.execute("SELECT var_nombre, var_precio FROM productos WHERE codigo=?", (sel[0],)).fetchone()
            if r and r[0] and r[1] is not None:
                vn = r[0]
        valores = [t("Normal")] + ([vn] if vn else [])
        self.tipo_item.configure(values=valores)
        self.tipo_item.set(valores[0])

    def marcar_sucio(self):
        self.menu_sucio = True
        self.actualizar_modo_menu()

    def actualizar_modo_menu(self):
        """Dice si estás creando un menú nuevo o editando uno, y si hay cambios sin guardar."""
        if self.menu_actual:
            texto, color = t("Editando menú: {n}").format(n=self.campos_menu["nombre"].get()), AZUL
        else:
            texto, color = t("Menú nuevo"), GRIS
        if self.menu_sucio:
            texto += "      ● " + t("cambios sin guardar")
            color = "#c0661a"
        self.lbl_modo_menu.configure(text=texto, text_color=color)
        self.lbl_cod_menu.configure(text=t("Código (no se puede cambiar)") if self.menu_actual
                                    else t("Código (vacío = automático)"))

    def agregar_item_menu(self):
        sel = self.tree_pick.selection()
        if not sel:
            self.aviso(t("Elige un producto de la lista de la derecha."), error=True)
            return
        txt = self.cant_item.get().strip()
        if not txt.isdigit() or int(txt) <= 0:
            messagebox.showerror(t("Cantidad"), t("La cantidad debe ser un número entero mayor que 0."))
            return
        variante = 0 if self.tipo_item.get() == t("Normal") else 1
        for par in self.menu_items:
            if par[0] == sel[0] and par[1] == variante:
                par[2] = int(txt)
                break
        else:
            self.menu_items.append([sel[0], variante, int(txt)])
        self.refrescar_contenido_menu()
        self.marcar_sucio()
        # queda listo para el siguiente producto
        self.busc_item.delete(0, "end")
        self.refrescar_picker()
        self.cant_item.delete(0, "end")
        self.cant_item.insert(0, "1")
        self.busc_item.focus_set()

    def refrescar_contenido_menu(self):
        self.tree_mc.delete(*self.tree_mc.get_children())
        with conectar() as c:
            datos = {r[0]: (r[1], r[2]) for r in c.execute("SELECT codigo, nombre, var_nombre FROM productos")}
        for item, var, q in self.menu_items:
            nom, vn = datos.get(item, (item, ""))
            self.tree_mc.insert("", "end", iid=f"{item}|{var}", values=(nom, (vn or "?") if var else t("Normal"), q))

    def quitar_item_menu(self):
        sel = self.tree_mc.selection()
        if sel:
            item, var = sel[0].rsplit("|", 1)
            self.menu_items[:] = [p for p in self.menu_items if not (p[0] == item and str(p[1]) == var)]
            self.refrescar_contenido_menu()
            self.marcar_sucio()
        else:
            self.aviso(t("Selecciona en la tabla el producto que quieres quitar del menú."), error=True)

    def cargar_menu(self, event=None):
        if self._ignorar_sel:
            return
        sel = self.tree_menu.selection()
        if not sel:
            return
        if sel[0] == self.menu_actual and self.menu_sucio:
            return          # ya está abierto y con cambios: no los pisa
        if self.menu_sucio and sel[0] != self.menu_actual:
            if not messagebox.askyesno(t("Menús"), t("Tienes cambios sin guardar en el menú que estabas editando.\n¿Descartarlos?")):
                self._ignorar_sel = True
                if self.menu_actual and self.tree_menu.exists(self.menu_actual):
                    self.tree_menu.selection_set(self.menu_actual)
                else:
                    self.tree_menu.selection_remove(sel)
                self.after(150, lambda: setattr(self, "_ignorar_sel", False))
                return
        with conectar() as c:
            f = c.execute("SELECT codigo, nombre, precio, categoria FROM productos WHERE codigo=? AND es_menu=1",
                          (sel[0],)).fetchone()
            items = c.execute("SELECT item, variante, cantidad FROM menu_items WHERE menu=? ORDER BY rowid",
                              (sel[0],)).fetchall()
        if not f:
            return
        for clave, v in (("codigo", f[0]), ("nombre", f[1]), ("precio", plain(f[2]))):
            self.poner(self.campos_menu[clave], v)
        self.campos_menu["codigo"].configure(state="disabled")
        self.menu_secc_m.set(f[3] if f[3] in secciones() else sin_secc())
        self.menu_items = [list(r) for r in items]
        self.menu_actual = f[0]
        self.menu_sucio = False
        self.refrescar_contenido_menu()
        self.sync_botones()

    def limpiar_menu(self, preguntar=False):
        if preguntar and self.menu_sucio and not messagebox.askyesno(
                t("Menús"), t("Tienes cambios sin guardar en el menú que estabas editando.\n¿Descartarlos?")):
            return
        self.campos_menu["codigo"].configure(state="normal")
        for e in self.campos_menu.values():
            e.delete(0, "end")
        self.menu_secc_m.set("Menú" if "Menú" in secciones() else sin_secc())
        self.menu_items = []
        self.menu_actual = None
        self.menu_sucio = False
        self.refrescar_contenido_menu()
        self.tree_menu.selection_remove(self.tree_menu.selection())
        self.actualizar_modo_menu()

    def guardar_menu(self):
        """Devuelve True si el menú quedó guardado."""
        editando = self.menu_actual
        cod = editando or self.campos_menu["codigo"].get().strip()
        nom = self.campos_menu["nombre"].get().strip()
        cat = self.menu_secc_m.get()
        cat = "" if cat == sin_secc() else cat
        try:
            precio = parse_num(self.campos_menu["precio"].get())
            if precio < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(t("Error"), t("El precio debe ser un número válido."))
            self.campos_menu["precio"].focus_set()
            return False
        if not nom:
            messagebox.showerror(t("Error"), t("El nombre es obligatorio."))
            self.campos_menu["nombre"].focus_set()
            return False
        if not self.menu_items and not messagebox.askyesno(
                t("Menú sin contenido"),
                t("Este menú no tiene productos adentro, así que el ticket no mostrará qué incluye.\n¿Guardarlo así?")):
            return False
        if not cod:
            cod = siguiente_codigo()
        with conectar() as c:
            ex = c.execute("SELECT nombre, es_menu FROM productos WHERE codigo=?", (cod,)).fetchone()
            if ex and not editando:
                messagebox.showerror(t("Error"), t("Ya existe «{n}» con el código {c}.\nUsa otro código, o haz clic en él en la tabla para editarlo.").format(n=ex[0], c=cod))
                return False
            if ex and not ex[1]:
                messagebox.showerror(t("Error"), t("Ese código ya pertenece a un producto normal; usa otro."))
                return False
            c.execute("INSERT INTO productos (codigo, nombre, precio, categoria, var_nombre, var_precio, es_menu) "
                      "VALUES (?,?,?,?,'',NULL,1) "
                      "ON CONFLICT(codigo) DO UPDATE SET nombre=excluded.nombre, precio=excluded.precio, "
                      "categoria=excluded.categoria, var_nombre='', var_precio=NULL, es_menu=1",
                      (cod, nom, precio, cat))
            c.execute("DELETE FROM menu_items WHERE menu=?", (cod,))
            c.executemany("INSERT OR REPLACE INTO menu_items (menu, item, variante, cantidad) VALUES (?,?,?,?)",
                          [(cod, i, v, q) for i, v, q in self.menu_items if i != cod])
        self.menu_actual = cod
        self.menu_sucio = False
        self.poner(self.campos_menu["codigo"], cod)
        self.campos_menu["codigo"].configure(state="disabled")
        self.refrescar_todo()
        self.aviso(t("Menú guardado: {n}").format(n=nom))
        return True

    def eliminar_menu(self):
        cod = self.menu_actual
        if not cod:
            self.aviso(t("Guarda el menú primero (o elígelo de la lista)."), error=True)
            return
        if messagebox.askyesno(t("Eliminar"), t("¿Eliminar el menú {cod}? Las ventas pasadas no se afectan.").format(cod=cod)):
            with conectar() as c:
                c.execute("DELETE FROM productos WHERE codigo=? AND es_menu=1", (cod,))
                c.execute("DELETE FROM menu_items WHERE menu=?", (cod,))
            self.limpiar_menu()
            self.refrescar_todo()
            self.aviso(t("Menú eliminado."))

    def menu_a_venta(self):
        """Agrega el menú que está abierto al pedido y te lleva a Venta."""
        if not self.menu_actual:
            self.aviso(t("Guarda el menú primero (o elígelo de la lista)."), error=True)
            return
        if self.menu_sucio and not self.guardar_menu():     # primero guarda los cambios pendientes
            return
        cod = self.menu_actual
        self.tabs.set(t("Venta"))
        self.agregar_codigo(cod)

    # ---------------------------- SECCIONES ----------------------------
    def construir_secciones(self):
        tab = self.tab_secc
        form = ctk.CTkFrame(tab)
        form.pack(fill="x", padx=5, pady=5)
        ctk.CTkLabel(form, text=t("Nombre de la sección")).grid(row=0, column=0, padx=8, pady=(8, 0), sticky="w")
        self.entry_secc = ctk.CTkEntry(form, width=260)
        self.entry_secc.grid(row=1, column=0, padx=8, pady=(0, 8))
        self.entry_secc.bind("<Return>", self.enter_seccion)
        ctk.CTkButton(form, text=t("Agregar"), width=90, fg_color="#2e8b57", hover_color="#236b43",
                      command=self.agregar_seccion).grid(row=1, column=1, padx=6)
        self.btn_secc_ren = ctk.CTkButton(form, text=t("Renombrar"), width=100, command=self.renombrar_seccion)
        self.btn_secc_ren.grid(row=1, column=2, padx=6)
        self.btn_secc_elim = ctk.CTkButton(form, text=t("Eliminar"), width=90, fg_color="#b22222", hover_color="#8b1a1a",
                                           command=self.eliminar_seccion)
        self.btn_secc_elim.grid(row=1, column=3, padx=6)
        ctk.CTkButton(form, text=t("Limpiar"), width=90, fg_color=GRIS,
                      command=self.limpiar_seccion).grid(row=1, column=4, padx=6)
        ctk.CTkLabel(tab, text=t("Ejemplos: Colaciones, Aperitivos, Menú, Bebidas, Postres. Para renombrar: haz clic en una sección de la tabla, "
                                 "escribe el nombre nuevo y pulsa Renombrar. Clic en zona vacía o Esc = deseleccionar."),
                     text_color=GRIS).pack()
        cuerpo = ctk.CTkFrame(tab, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True)
        cuerpo.grid_columnconfigure(0, weight=1)
        cuerpo.grid_columnconfigure(1, weight=1)
        cuerpo.grid_rowconfigure(0, weight=1)
        izq, der = ctk.CTkFrame(cuerpo), ctk.CTkFrame(cuerpo)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        der.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.tree_secc = self.crear_tabla(izq, ("seccion", "n"), (t("Sección"), t("Nº de productos")), (240, 110))
        self.tree_secc.bind("<<TreeviewSelect>>", self.cargar_seccion, add="+")
        self.soltar_en_vacio(self.tree_secc, self.limpiar_seccion)
        ctk.CTkLabel(der, text=t("Productos de la sección seleccionada"), font=fuente(14, True)).pack(pady=(8, 0))
        self.tree_secc_prod = self.crear_tabla(der, ("codigo", "nombre", "precio"),
                                               (t("Código"), t("Producto"), t("Precio")), (70, 220, 90))

    def refrescar_secciones(self):
        self.tree_secc.delete(*self.tree_secc.get_children())
        with conectar() as c:
            for nombre in secciones():
                n = c.execute("SELECT COUNT(*) FROM productos WHERE categoria=?", (nombre,)).fetchone()[0]
                self.tree_secc.insert("", "end", iid=nombre, values=(nombre, n))
        self.tree_secc_prod.delete(*self.tree_secc_prod.get_children())

    def limpiar_seccion(self):
        self.entry_secc.delete(0, "end")
        self.tree_secc.selection_remove(self.tree_secc.selection())
        self.tree_secc_prod.delete(*self.tree_secc_prod.get_children())

    def cargar_seccion(self, event=None):
        sel = self.tree_secc.selection()
        self.tree_secc_prod.delete(*self.tree_secc_prod.get_children())
        if not sel:
            return
        self.entry_secc.delete(0, "end")
        self.entry_secc.insert(0, sel[0])
        with conectar() as c:
            for cod, nom, pre in c.execute("SELECT codigo, nombre, precio FROM productos "
                                           "WHERE categoria=? ORDER BY nombre", (sel[0],)):
                self.tree_secc_prod.insert("", "end", values=(cod, nom, fmt(pre)))

    def enter_seccion(self, event=None):
        """Enter: si hay una sección elegida y el nombre cambió, la renombra; si no, agrega una nueva."""
        sel = self.tree_secc.selection()
        if sel and self.entry_secc.get().strip() != sel[0]:
            self.renombrar_seccion()
        elif not sel:
            self.agregar_seccion()

    def agregar_seccion(self):
        nombre = self.entry_secc.get().strip()
        if not nombre:
            messagebox.showerror(t("Sección"), t("Escribe un nombre."))
            self.entry_secc.focus_set()
            return
        try:
            with conectar() as c:
                c.execute("INSERT INTO categorias (nombre) VALUES (?)", (nombre,))
        except sqlite3.IntegrityError:
            messagebox.showerror(t("Sección"), t("Esa sección ya existe."))
            return
        self.entry_secc.delete(0, "end")
        self.refrescar_todo()
        self.aviso(t("Sección agregada: {n}").format(n=nombre))

    def renombrar_seccion(self):
        sel = self.tree_secc.selection()
        nuevo = self.entry_secc.get().strip()
        if not sel or not nuevo:
            self.aviso(t("Selecciona una sección y escribe el nombre nuevo."), error=True)
            return
        viejo = sel[0]
        try:
            with conectar() as c:
                c.execute("UPDATE categorias SET nombre=? WHERE nombre=?", (nuevo, viejo))
                c.execute("UPDATE productos SET categoria=? WHERE categoria=?", (nuevo, viejo))
        except sqlite3.IntegrityError:
            messagebox.showerror(t("Sección"), t("Ya existe una sección con ese nombre."))
            return
        if self.seccion_actual == viejo:
            self.seccion_actual = nuevo
        self.entry_secc.delete(0, "end")
        self.refrescar_todo()
        self.aviso(t("Sección renombrada: {a} → {b}").format(a=viejo, b=nuevo))

    def eliminar_seccion(self):
        sel = self.tree_secc.selection()
        if not sel:
            self.aviso(t("Selecciona una sección de la tabla."), error=True)
            return
        nombre = sel[0]
        if messagebox.askyesno(t("Eliminar"), t("¿Eliminar la sección '{n}'?\nSus productos NO se borran, quedan sin sección.").format(n=nombre)):
            with conectar() as c:
                c.execute("UPDATE productos SET categoria='' WHERE categoria=?", (nombre,))
                c.execute("DELETE FROM categorias WHERE nombre=?", (nombre,))
            self.entry_secc.delete(0, "end")
            self.refrescar_todo()
            self.aviso(t("Sección eliminada."))

    # ----------------- RESUMEN VISUAL (lo vendido y cantidades) -----------------
    def construir_resumen(self, padre):
        w = {}
        w["titulo"] = ctk.CTkLabel(padre, text="", font=fuente(15, True))
        w["titulo"].pack(anchor="w", padx=12, pady=(8, 0))
        w["total"] = ctk.CTkLabel(padre, text="", font=fuente(28, True), text_color="#2e8b57")
        w["total"].pack(anchor="w", padx=12)
        w["info"] = ctk.CTkLabel(padre, text="", font=fuente(13))
        w["info"].pack(anchor="w", padx=12)
        w["tabla"] = self.crear_tabla(padre, ("p", "c", "i"),
                                      (t("Producto"), t("Cant."), t("Importe")), (240, 60, 110), alto=4)
        return w

    def limpiar_resumen(self, w):
        for k in ("titulo", "total", "info"):
            w[k].configure(text="")
        w["tabla"].delete(*w["tabla"].get_children())

    def llenar_resumen(self, w, titulo, cid):
        """cid=None -> ventas abiertas (aún sin cerrar); cid=N -> esa jornada cerrada."""
        cond, par = ("v.cierre_id IS NULL", ()) if cid is None else ("v.cierre_id=?", (cid,))
        with conectar() as c:
            n, total, desde, hasta = c.execute(
                f"SELECT COUNT(*), COALESCE(SUM(v.total), 0), MIN(v.fecha), MAX(v.fecha) "
                f"FROM ventas v WHERE {cond}", par).fetchone()
            filas = c.execute(
                f"SELECT d.nombre, SUM(d.cantidad), SUM(d.precio * d.cantidad) FROM detalle_venta d "
                f"JOIN ventas v ON v.id = d.venta_id WHERE {cond} GROUP BY d.nombre "
                f"ORDER BY 2 DESC, 1", par).fetchall()
        unidades = sum(f[1] for f in filas)
        horario = f"{desde[11:16]} – {hasta[11:16]}" if n else "-"
        w["titulo"].configure(text=titulo)
        w["total"].configure(text=money(total))
        w["info"].configure(text=t("Ventas: {n}   ·   Productos: {u}   ·   Horario: {h}").format(
            n=n, u=unidades, h=horario))
        w["tabla"].delete(*w["tabla"].get_children())
        for nombre, cant, imp in filas:
            w["tabla"].insert("", "end", values=(nombre, cant, fmt(imp)))

    # ------------------------ REPORTE DEL DÍA ------------------------
    def construir_reporte(self):
        tab = self.tab_rep
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=5)
        self.lbl_rep = ctk.CTkLabel(top, text="", font=fuente(20, True))
        self.lbl_rep.pack(side="left", padx=10)
        self.btn_cerrar_dia = ctk.CTkButton(top, text=t("CERRAR DÍA"), fg_color="#d9822b", hover_color="#b36a20",
                                            command=self.cerrar_dia)
        self.btn_cerrar_dia.pack(side="right", padx=5)
        self.btn_anular = ctk.CTkButton(top, text=t("Anular venta"), fg_color="#b22222", hover_color="#8b1a1a",
                                        command=self.anular_venta)
        self.btn_anular.pack(side="right", padx=5)
        self.btn_reimprimir = ctk.CTkButton(top, text=t("Ver / reimprimir ticket"), command=self.reimprimir)
        self.btn_reimprimir.pack(side="right", padx=5)
        ctk.CTkLabel(tab, text=t("Haz clic en una venta para ver su detalle (doble clic = ver su ticket). "
                                 "Si te equivocaste, usa «Anular venta» y vuelve a ingresar el pedido correcto."),
                     text_color=GRIS).pack()
        cuerpo = ctk.CTkFrame(tab, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True)
        cuerpo.grid_columnconfigure(0, weight=1)
        cuerpo.grid_columnconfigure(1, weight=2)
        cuerpo.grid_rowconfigure(0, weight=1)
        izq, der = ctk.CTkFrame(cuerpo), ctk.CTkFrame(cuerpo)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        der.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.tree_rep = self.crear_tabla(izq, ("id", "hora", "total"),
                                         (t("Ticket"), t("Hora"), t("Total")), (70, 90, 100))
        self.tree_rep.bind("<<TreeviewSelect>>", self.mostrar_detalle, add="+")
        self.tree_rep.bind("<Double-1>", lambda e: self.reimprimir())
        self.tree_rep.bind("<Return>", lambda e: self.reimprimir())
        self.soltar_en_vacio(self.tree_rep, lambda: self.tree_rep.selection_remove(self.tree_rep.selection()))
        self.lbl_sin_ventas = ctk.CTkLabel(self.tree_rep.master, text=t("Todavía no hay ventas.\nCuando cobres, aparecerán aquí."),
                                           text_color=GRIS, font=fuente(14), fg_color="white")
        self.res_rep = self.construir_resumen(der)
        ctk.CTkLabel(der, text=t("Detalle de la venta seleccionada"), font=fuente(13, True)).pack(anchor="w", padx=12)
        self.tree_det = self.crear_tabla(der, ("nombre", "cant", "precio", "importe"),
                                         (t("Producto"), t("Cant."), t("Precio"), t("Importe")), (240, 60, 90, 100),
                                         alto=5)
        self.tree_det.tag_configure("sub", foreground=GRIS)

    def refrescar_reporte(self):
        previo = self.tree_rep.selection()
        self.tree_rep.delete(*self.tree_rep.get_children())
        self.tree_det.delete(*self.tree_det.get_children())
        with conectar() as c:
            filas = c.execute("SELECT id, fecha, total FROM ventas WHERE cierre_id IS NULL "
                              "ORDER BY id DESC").fetchall()
        for vid, fecha, total in filas:
            self.tree_rep.insert("", "end", iid=str(vid), values=(vid, fecha[11:], fmt(total)))
        if filas:
            self.lbl_sin_ventas.place_forget()
        else:
            self.lbl_sin_ventas.place(relx=0.5, rely=0.3, anchor="center")
        if previo and self.tree_rep.exists(previo[0]):
            self.tree_rep.selection_set(previo[0])
        suma = sum(f[2] for f in filas)
        self.lbl_rep.configure(text=t("Ventas del día: {n}   |   Total: {m}").format(n=len(filas), m=money(suma)))
        self.llenar_resumen(self.res_rep, t("Ventas aún sin cerrar"), None)

    def mostrar_detalle(self, event=None):
        self.tree_det.delete(*self.tree_det.get_children())
        sel = self.tree_rep.selection()
        if not sel:
            return
        for nombre, precio, cant, extra in lineas_venta(int(sel[0])):
            self.tree_det.insert("", "end", values=(nombre, cant, fmt(precio), fmt(precio * cant)))
            for texto in contenido_lineas(extra, cant):      # lo que incluye el menú, bajo la línea
                self.tree_det.insert("", "end", tags=("sub",), values=("      - " + texto, "", "", ""))

    def reimprimir(self):
        sel = self.tree_rep.selection()
        if sel:
            imprimir_ticket(int(sel[0]), self)
        else:
            self.aviso(t("Selecciona una venta de la tabla."), error=True)

    def anular_venta(self):
        sel = self.tree_rep.selection()
        if not sel:
            self.aviso(t("Selecciona la venta que quieres anular."), error=True)
            return
        vid = int(sel[0])
        total = self.tree_rep.item(sel[0], "values")[2]
        if not messagebox.askyesno(t("Anular venta"),
                                   t("¿Anular la venta #{v} por {m}?\nSe borra del contador del día y no se puede deshacer.")
                                   .format(v=vid, m=f"{CFG['moneda']}{total}")):
            return
        with conectar() as c:
            c.execute("DELETE FROM detalle_venta WHERE venta_id=?", (vid,))
            c.execute("DELETE FROM ventas WHERE id=? AND cierre_id IS NULL", (vid,))
        try:
            os.remove(os.path.join(CARPETA_TICKETS, f"ticket_{vid}.txt"))
        except OSError:
            pass
        self.refrescar_reporte()
        self.aviso(t("Venta #{v} anulada.").format(v=vid))

    def cerrar_dia(self):
        with conectar() as c:
            filas = c.execute("SELECT id, total FROM ventas WHERE cierre_id IS NULL ORDER BY id").fetchall()
        if not filas:
            self.aviso(t("No hay ventas abiertas para cerrar."), error=True)
            return
        ids = [f[0] for f in filas]
        total = sum(f[1] for f in filas)
        if not messagebox.askyesno(t("Cerrar día"),
                                   t("Se guardará el registro de {n} ventas por {m} y el contador volverá a 0.\n¿Continuar?")
                                   .format(n=len(ids), m=money(total))):
            return
        ahora = datetime.datetime.now()
        ruta = os.path.join(CARPETA_CIERRES, f"cierre_{ahora:%Y-%m-%d_%H%M%S}.csv")
        exportar_csv(ids, ruta)
        with conectar() as c:
            cur = c.execute("INSERT INTO cierres (fecha, n_ventas, total, archivo) VALUES (?,?,?,?)",
                            (ahora.strftime("%Y-%m-%d %H:%M:%S"), len(ids), total, ruta))
            cid = cur.lastrowid
            c.execute("UPDATE ventas SET cierre_id=? WHERE cierre_id IS NULL", (cid,))
        respaldar_db()
        self.refrescar_reporte()
        self.refrescar_cierres()
        # te lleva directo al resumen visual del cierre recién hecho
        self.tabs.set(t("Cierres"))
        self.tree_cie.selection_set(str(cid))
        self.mostrar_ventas_cierre()
        if messagebox.askyesno(t("Día cerrado"),
                               t("Registro guardado en la pestaña «Cierres».\nArchivo para Excel:\n{r}\n\n¿Abrir la carpeta?")
                               .format(r=os.path.abspath(ruta))):
            abrir_carpeta(ruta)

    # ------------------------------ CIERRES ------------------------------
    def construir_cierres(self):
        tab = self.tab_cie
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=5)
        ctk.CTkLabel(top, text=t("Historial de días cerrados"), font=fuente(18, True)).pack(side="left", padx=10)
        self.btn_elim_cierre = ctk.CTkButton(top, text=t("Eliminar registro"), fg_color="#b22222", hover_color="#8b1a1a",
                                             command=self.eliminar_cierre)
        self.btn_elim_cierre.pack(side="right", padx=5)
        self.btn_exportar = ctk.CTkButton(top, text=t("Exportar a Excel (CSV)"), command=self.reexportar_cierre)
        self.btn_exportar.pack(side="right", padx=5)
        ctk.CTkLabel(tab, text=t("Haz clic en un cierre para ver lo que se vendió y sus tickets."),
                     text_color=GRIS).pack()
        cuerpo = ctk.CTkFrame(tab, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True)
        cuerpo.grid_columnconfigure(0, weight=2)
        cuerpo.grid_columnconfigure(1, weight=3)
        cuerpo.grid_rowconfigure(0, weight=1)
        izq, der = ctk.CTkFrame(cuerpo), ctk.CTkFrame(cuerpo)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        der.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.tree_cie = self.crear_tabla(izq, ("id", "fecha", "n", "total"),
                                         (t("N°"), t("Fecha de cierre"), t("Ventas"), t("Total")), (50, 150, 70, 100))
        self.tree_cie.bind("<<TreeviewSelect>>", self.mostrar_ventas_cierre, add="+")
        self.lbl_sin_cierres = ctk.CTkLabel(self.tree_cie.master,
                                            text=t("Todavía no hay días cerrados.\nUsa «CERRAR DÍA» en «Reporte del día»."),
                                            text_color=GRIS, font=fuente(14), fg_color="white")
        self.res_cie = self.construir_resumen(der)
        fila = ctk.CTkFrame(der, fg_color="transparent")
        fila.pack(fill="x", padx=12)
        ctk.CTkLabel(fila, text=t("Tickets de este cierre"), font=fuente(13, True)).pack(side="left")
        self.btn_ver_ticket = ctk.CTkButton(fila, text=t("Ver ticket"), width=110, height=30,
                                            command=self.ver_ticket_cierre)
        self.btn_ver_ticket.pack(side="right")
        self.tree_cie_v = self.crear_tabla(der, ("id", "hora", "total"),
                                           (t("Ticket"), t("Hora"), t("Total")), (70, 90, 100), alto=5)
        self.tree_cie_v.bind("<Double-1>", self.ver_ticket_cierre)
        self.tree_cie_v.bind("<Return>", self.ver_ticket_cierre)

    def refrescar_cierres(self):
        previo = self.tree_cie.selection()
        self.tree_cie.delete(*self.tree_cie.get_children())
        self.tree_cie_v.delete(*self.tree_cie_v.get_children())
        self.limpiar_resumen(self.res_cie)
        with conectar() as c:
            for cid, fecha, n, total in c.execute(
                    "SELECT id, fecha, n_ventas, total FROM cierres ORDER BY id DESC"):
                self.tree_cie.insert("", "end", iid=str(cid), values=(cid, fecha, n, money(total)))
        hijos = self.tree_cie.get_children()
        if hijos:
            self.lbl_sin_cierres.place_forget()
            # deja elegido un cierre (el que ya estaba, o el más reciente) para que no se vea vacío
            elegido = previo[0] if previo and self.tree_cie.exists(previo[0]) else hijos[0]
            self.tree_cie.selection_set(elegido)
            self.mostrar_ventas_cierre()
        else:
            self.lbl_sin_cierres.place(relx=0.5, rely=0.3, anchor="center")

    def mostrar_ventas_cierre(self, event=None):
        self.tree_cie_v.delete(*self.tree_cie_v.get_children())
        sel = self.tree_cie.selection()
        if not sel:
            self.limpiar_resumen(self.res_cie)
            return
        cid = int(sel[0])
        with conectar() as c:
            for vid, fecha, total in c.execute(
                    "SELECT id, fecha, total FROM ventas WHERE cierre_id=? ORDER BY id", (cid,)):
                self.tree_cie_v.insert("", "end", iid=str(vid), values=(vid, fecha[11:], fmt(total)))
            fecha_cierre = c.execute("SELECT fecha FROM cierres WHERE id=?", (cid,)).fetchone()
        self.llenar_resumen(self.res_cie,
                            t("Cierre N° {n}  —  {f}").format(n=cid, f=fecha_cierre[0] if fecha_cierre else ""), cid)

    def ver_ticket_cierre(self, event=None):
        sel = self.tree_cie_v.selection()
        if sel:
            ventana_ticket(self, int(sel[0]))
        else:
            self.aviso(t("Elige un ticket de la lista para verlo."), error=True)

    def reexportar_cierre(self):
        sel = self.tree_cie.selection()
        if not sel:
            self.aviso(t("Selecciona un cierre de la tabla."), error=True)
            return
        cid = int(sel[0])
        with conectar() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM ventas WHERE cierre_id=? ORDER BY id", (cid,))]
            fecha, archivo = c.execute("SELECT fecha, archivo FROM cierres WHERE id=?", (cid,)).fetchone()
        ruta = archivo or os.path.join(CARPETA_CIERRES, f"cierre_{cid}.csv")
        exportar_csv(ids, ruta)
        if messagebox.askyesno(t("Exportar"), t("Archivo para Excel guardado en:\n{r}\n\n¿Abrir la carpeta?").format(r=os.path.abspath(ruta))):
            abrir_carpeta(ruta)

    def eliminar_cierre(self):
        sel = self.tree_cie.selection()
        if not sel:
            self.aviso(t("Selecciona un cierre de la tabla."), error=True)
            return
        cid = int(sel[0])
        if not messagebox.askyesno(t("Eliminar registro"),
                                   t("¿Eliminar el registro del cierre N° {n} y todas sus ventas?\n"
                                     "No se puede deshacer (el archivo CSV, si existe, no se borra).").format(n=cid)):
            return
        with conectar() as c:
            c.execute("DELETE FROM detalle_venta WHERE venta_id IN (SELECT id FROM ventas WHERE cierre_id=?)", (cid,))
            c.execute("DELETE FROM ventas WHERE cierre_id=?", (cid,))
            c.execute("DELETE FROM cierres WHERE id=?", (cid,))
        self.refrescar_cierres()
        self.aviso(t("Cierre N° {n} eliminado.").format(n=cid))

    # --------------------------- CONFIGURACIÓN ---------------------------
    def construir_config(self):
        tab = self.tab_cfg
        tab.grid_columnconfigure(0, weight=3)
        tab.grid_columnconfigure(1, weight=2)
        tab.grid_rowconfigure(0, weight=1)
        izq = ctk.CTkScrollableFrame(tab)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        der = ctk.CTkFrame(tab)
        der.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        ctk.CTkLabel(izq, text=t("Datos que aparecen en el ticket"), font=fuente(16, True)).pack(anchor="w", pady=(4, 6))
        self.cfg_entries = {}
        campos = (("nombre_negocio", t("Nombre del negocio")), ("nombre_jefe", t("Nombre del dueño / jefe")),
                  ("rut", t("RUT")), ("direccion", t("Dirección (calle y comuna)")), ("telefono", t("Teléfono")),
                  ("mensaje_final", t("Mensaje al final del ticket")))
        for clave, etiqueta in campos:
            ctk.CTkLabel(izq, text=etiqueta).pack(anchor="w")
            e = ctk.CTkEntry(izq, width=380)
            e.pack(anchor="w", pady=(0, 8))
            self.cfg_entries[clave] = e
        ctk.CTkLabel(izq, text=t("(Los campos que dejes vacíos no se imprimen)"), text_color=GRIS).pack(anchor="w", pady=(0, 10))

        ctk.CTkLabel(izq, text=t("Precios e impuesto"), font=fuente(16, True)).pack(anchor="w", pady=(6, 6))
        for clave, etiqueta in (("impuesto", t("IVA % incluido en los precios (0 = no mostrar, 19 = IVA)")),
                                ("moneda", t("Símbolo de moneda"))):
            ctk.CTkLabel(izq, text=etiqueta).pack(anchor="w")
            e = ctk.CTkEntry(izq, width=140)
            e.pack(anchor="w", pady=(0, 8))
            self.cfg_entries[clave] = e
        ctk.CTkLabel(izq, text=t("Decimales")).pack(anchor="w")
        self.cfg_decimales = ctk.CTkOptionMenu(izq, values=["0", "2"], width=140, command=self.vista_previa)
        self.cfg_decimales.pack(anchor="w", pady=(0, 8))
        ctk.CTkLabel(izq, text=t("Ancho del papel")).pack(anchor="w")
        self.cfg_papel = ctk.CTkOptionMenu(izq, values=["58 mm", "80 mm"], width=140, command=self.vista_previa)
        self.cfg_papel.pack(anchor="w", pady=(0, 12))

        ctk.CTkLabel(izq, text=t("Impresora térmica USB (opcional)"), font=fuente(16, True)).pack(anchor="w", pady=(6, 6))
        for clave, etiqueta in (("imp_vid", t("Vendor ID (hex, ej: 04b8)")), ("imp_pid", t("Product ID (hex, ej: 0e15)"))):
            ctk.CTkLabel(izq, text=etiqueta).pack(anchor="w")
            e = ctk.CTkEntry(izq, width=140)
            e.pack(anchor="w", pady=(0, 8))
            self.cfg_entries[clave] = e
        for e in self.cfg_entries.values():
            e.bind("<KeyRelease>", self.vista_previa)

        ctk.CTkLabel(der, text=t("Vista previa del ticket"), font=fuente(16, True)).pack(pady=(10, 0))
        self.lbl_papel = ctk.CTkLabel(der, text="", text_color=GRIS)
        self.lbl_papel.pack(pady=(0, 6))
        self.papel_frame = ctk.CTkFrame(der, fg_color="transparent")
        self.papel_frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        # barra fija al pie: siempre visible, sin tener que bajar con la rueda
        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ctk.CTkButton(barra, text=t("GUARDAR CONFIGURACIÓN"), height=42, fg_color="#2e8b57",
                      hover_color="#236b43", command=self.guardar_config_ui).pack(side="left", padx=(4, 8))
        ctk.CTkButton(barra, text=t("Imprimir ticket de prueba"), height=42, fg_color=GRIS,
                      command=self.imprimir_prueba).pack(side="left", padx=4)
        self.lbl_cfg_estado = ctk.CTkLabel(barra, text="", font=fuente(14, True), text_color="#c0661a")
        self.lbl_cfg_estado.pack(side="left", padx=14)
        self.cargar_config_en_form()

    def cargar_config_en_form(self):
        for clave, e in self.cfg_entries.items():
            e.delete(0, "end")
            e.insert(0, CFG[clave])
        self.cfg_decimales.set(CFG["decimales"])
        self.cfg_papel.set("80 mm" if CFG["papel"] == "80" else "58 mm")
        self.vista_previa()

    def valores_config_form(self):
        datos = {k: e.get().strip() for k, e in self.cfg_entries.items()}
        datos["decimales"] = self.cfg_decimales.get()
        datos["papel"] = "80" if self.cfg_papel.get().startswith("80") else "58"
        return datos

    @contextlib.contextmanager
    def config_temporal(self):
        """Mientras dura el bloque, el programa usa lo escrito en el formulario (aunque no esté guardado)."""
        guardado = dict(CFG)
        try:
            datos = self.valores_config_form()
            try:
                datos["impuesto"] = plain(parse_num(datos["impuesto"] or "0"))
            except ValueError:
                datos["impuesto"] = "0"
            CFG.update(datos)
            yield
        finally:
            CFG.clear()
            CFG.update(guardado)

    def texto_ejemplo(self):
        items = [("Menú 2b", 8000, 1, "1 x Arroz chaufa\n1 x Rollito primavera\n1 x Bebida"), ("Té", 1000, 2)]
        sub, imp, tot = calcular_totales(sum(it[1] * it[2] for it in items))
        return armar_ticket(123, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), items, sub, imp, tot)

    def vista_previa(self, _=None):
        """Se actualiza sola mientras escribes; no hace falta guardar para ver cómo queda."""
        with self.config_temporal():
            texto = self.texto_ejemplo()
            papel = CFG["papel"]
        for w in self.papel_frame.winfo_children():
            w.destroy()
        crear_papel(self.papel_frame, texto, papel)
        self.lbl_papel.configure(text=t("Así se verá impreso (papel de {n} mm)").format(n=papel))
        nuevo = self.valores_config_form()
        sucio = any(str(nuevo[k]) != str(CFG[k]) for k in nuevo)
        self.lbl_cfg_estado.configure(text="● " + t("Cambios sin guardar") if sucio else "")

    def imprimir_prueba(self):
        with self.config_temporal():
            enviar_a_impresora(self.texto_ejemplo(), self, t("Ticket de prueba"))

    def guardar_config_ui(self):
        datos = self.valores_config_form()
        try:
            imp = parse_num(datos["impuesto"] or "0")
            if not 0 <= imp < 100:
                raise ValueError
            datos["impuesto"] = plain(imp)
        except ValueError:
            messagebox.showerror(t("Configuración"), t("El impuesto debe ser un número entre 0 y 99."))
            return
        for k in ("imp_vid", "imp_pid"):
            if datos[k]:
                try:
                    int(datos[k], 16)
                except ValueError:
                    messagebox.showerror(t("Configuración"), t("Los IDs de la impresora deben estar en hexadecimal (ej: 04b8)."))
                    return
        if not datos["nombre_negocio"]:
            messagebox.showerror(t("Configuración"), t("El nombre del negocio no puede estar vacío."))
            return
        guardar_config(datos)
        self.title(f"POS - {CFG['nombre_negocio']}")
        self.cargar_config_en_form()
        self.refrescar_todo()
        self.aviso(t("Guardado. Los próximos tickets usarán estos datos."))


if __name__ == "__main__":
    iniciar_db()
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    App().mainloop()
