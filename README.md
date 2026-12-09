# Comida-China
Proyecto independiente de pagina para boletas y comida

## POS (beta)
POS sencillo para restaurante (Python + CustomTkinter + SQLite).

### Requisitos
- Python 3.10+
- `pip install -r requirements.txt`

### Ejecutar
- `python pos.py` o doble clic en `iniciar_pos.bat` (Windows)

La base de datos `pos.db` se crea sola la primera vez (con productos de ejemplo).

## Versión web (Django) — en desarrollo

Misma idea del POS, pero como página: se usa desde el navegador del computador de la caja
(o desde un celular/tablet en la misma red).

**Secciones**
- *Panel principal*: ventas del día, ingresos, más vendidos y últimos 7 días.
- *Nueva venta*: búsqueda, categorías, menús, descuento (monto o %), método de pago, vuelto y comprobante.
- *Boletas e historial*: búsqueda por folio y fechas, detalle completo y reimpresión.
- *Productos*, *Categorías* y *Menús y combos* (solo administradores): se administran desde el sistema.
  El precio de un menú se calcula con los precios actuales de sus productos.

El comprobante es un **documento interno de venta**; no es una boleta electrónica válida ante el SII.

Primera vez:

```
pip install -r requirements-web.txt
python manage.py migrate
python manage.py createsuperuser          # usuario y clave para entrar
python manage.py cargar_ejemplo           # productos de ejemplo
# o, para traer productos, menús y datos del negocio del programa de escritorio:
python manage.py importar_pos_db ruta\a\pos.db
python manage.py runserver
```

Abre http://localhost:8000. Los datos del negocio y la impresora se editan por ahora en `/admin/`.
Para que un trabajador (sin acceso a administración) solo venda, crea su usuario en `/admin/` sin marcar «Staff».
En Windows también puedes usar `iniciar_web.bat`.

**Impresión de la boleta**
- *Navegador*: botón "Imprimir", sirve con cualquier impresora instalada (la hoja sale a 58 u 80 mm según Configuración).
- *USB directo (ESC/POS)*: pon el Vendor ID y Product ID en Configuración. Solo funciona si Django corre en el PC que tiene la impresora conectada.

Pruebas: `python manage.py test`.
