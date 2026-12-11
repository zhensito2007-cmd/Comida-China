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

Doble clic en `iniciar_web.bat`: arranca en modo producción (`DEBUG=0`), crea sola la clave secreta (archivo `.secret_key`, no se sube a GitHub; guárdala junto con tus respaldos), hace un respaldo, aplica migraciones y muestra las direcciones para entrar desde otros aparatos (`http://<IP-del-PC>:8000`).
- **Red del local:** solo se aceptan `localhost`, el nombre y las IP de este computador (se detectan al iniciar; si la IP cambia, reinicia). No se usa `ALLOWED_HOSTS=*`. Para otros nombres: `set ALLOWED_HOSTS=caja.local,192.168.1.50`. Si Windows pregunta por el Firewall, permite solo la red **privada**.
- Sin internet funciona igual: nada depende de servicios externos (internet solo hace falta para instalar).
- Con HTTPS (certificado): `HTTPS=1` y `CSRF_TRUSTED_ORIGINS=https://tu-dominio`.
- `runserver` sirve para una red interna pequeña; para algo más robusto usa un servidor WSGI (waitress/gunicorn).

**Respaldos y restauración**
- Se crean solos al iniciar el sistema y al cerrar la caja, y a mano en *Configuración → Respaldar ahora* o con `python manage.py respaldar`. Quedan en la carpeta `respaldos/` (los últimos 30). Son copias consistentes aunque el sistema esté en uso.
- **Restaurar** (con el sistema web cerrado): `python manage.py restaurar ultimo` (o la ruta de un archivo). Pide que escribas `RESTAURAR` y, antes de reemplazar nada, guarda una copia de la base actual (`...-antes-de-restaurar.sqlite3`). Un archivo dañado o que no sea de este sistema se rechaza sin tocar la base.
- **Copias externas (importante):** la carpeta `respaldos/` está en el mismo computador; si este se daña o lo roban, se pierde todo junto. Copia esa carpeta fuera del PC con regularidad:
  - a un pendrive o disco externo (idealmente uno que se guarde fuera del local), o
  - a una carpeta sincronizada de la nube (Google Drive, OneDrive), o
  - automático en Windows (Programador de tareas, cada noche): `robocopy "C:\ruta\Comida-China\respaldos" "E:\respaldos-pos" /E /XO`
  - Los respaldos contienen ventas y cuentas de usuario: guárdalos donde solo tú accedas.
  - Para recuperar en otro PC: instala el sistema, copia un respaldo y usa `restaurar`.

Pruebas: `python manage.py test`.
