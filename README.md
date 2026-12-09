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

**Secciones** (en el menú lateral)
- *Panel principal* (admin): ventas del día, ingresos, más vendidos y últimos 7 días.
- *Nueva venta*: búsqueda, categorías, menús, descuento (monto o %), método de pago, vuelto y comprobante.
- *Boletas e historial*: búsqueda por folio y fechas, detalle completo y reimpresión.
- *Productos*, *Categorías* y *Menús y combos* (admin): el precio de un menú se calcula con los precios actuales de sus productos.
- *Personal y usuarios* (admin): crear, editar, activar/desactivar. No puedes quitarte el rol ni desactivarte, y siempre queda un administrador activo.
- *Estadísticas y reportes* (admin): ingresos por día/semana/mes, métodos de pago, productos y menús más vendidos.
- *Cierre de caja* (admin): resumen de las ventas aún sin cerrar, fondo inicial, efectivo esperado (fondo + ventas en efectivo) y diferencia con lo contado. Cada cierre queda guardado y se puede imprimir.
- *Configuración* (admin): datos del negocio, IVA, ancho de papel e impresora USB.

**Roles**: *Administrador* (usuario «Staff») accede a todo; *Trabajador* solo a Nueva venta y Boletas e historial.
Si no es administrador y entra a una sección restringida, ve una página de «sin permiso».

El comprobante es un **documento interno de venta**; no es una boleta electrónica válida ante el SII.

Primera vez:

```
pip install -r requirements-web.txt
python manage.py migrate
python manage.py createsuperuser          # el primer administrador (la clave no se ve al escribirla)
python manage.py cargar_ejemplo           # productos de ejemplo (opcional)
# o, para traer productos, menús y datos del negocio del programa de escritorio:
python manage.py importar_pos_db ruta\a\pos.db
python manage.py runserver
```

Abre http://localhost:8000, entra y crea a los trabajadores en *Personal y usuarios*.
En Windows también puedes usar `iniciar_web.bat`.

**Impresión de la boleta**
- *Navegador*: botón "Imprimir", sirve con cualquier impresora instalada (la hoja sale a 58 u 80 mm según Configuración).
- *USB directo (ESC/POS)*: pon el Vendor ID y Product ID en Configuración. Solo funciona si Django corre en el PC que tiene la impresora conectada.

**Uso en el local (producción)**
```
set DEBUG=0
set SECRET_KEY=<una clave larga y aleatoria, guárdala>
set ALLOWED_HOSTS=192.168.1.50,localhost     # la IP del PC de la caja
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py runserver 0.0.0.0:8000
```
- Con `DEBUG=0` el sistema se niega a arrancar si falta `SECRET_KEY`.
- Si lo publicas con HTTPS (certificado): `HTTPS=1` y `CSRF_TRUSTED_ORIGINS=https://tu-dominio`.
- Respaldo: copia el archivo `db.sqlite3` (cierra el programa antes o usa «Guardar como» con el servidor detenido).
- `runserver` sirve para una red interna pequeña; para internet usa un servidor WSGI (gunicorn/waitress) detrás de HTTPS.

Pruebas: `python manage.py test`.
