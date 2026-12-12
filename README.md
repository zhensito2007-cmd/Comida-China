# Comida-China

Sistema de punto de venta (POS) web para un local pequeño: registra ventas, emite un **comprobante interno**,
lleva el historial, el cierre de caja y los respaldos. Pensado para restaurantes, cafeterías y comida rápida, y
adaptable a otros negocios pequeños. Funciona en el computador de la caja, sin internet y sin servicios de pago.

**Requisitos:** Python 3.12 o superior (se probó con 3.13 y Django 6.1) y las dependencias de `requirements-web.txt`
(Django, WhiteNoise, python-escpos, pyusb). Una impresora térmica es opcional. Base de datos: SQLite (un archivo).

## Versión web (Django) — versión principal

Misma idea del POS, pero como página: se usa desde el navegador del computador de la caja
(o desde un celular/tablet en la misma red).

**Secciones** (en el menú lateral)
- *Panel principal* (admin): ventas del día, ingresos, más vendidos y últimos 7 días.
- *Nueva venta*: búsqueda, categorías, menús, descuento (monto o %, solo administrador salvo que se habilite en Configuración), método de pago, vuelto y comprobante. Cada cobro lleva un identificador: un doble clic o un reintento tras un corte de conexión **no duplica** la venta, la recupera.
- *Boletas e historial*: búsqueda por folio y fechas, cajero de cada venta, detalle completo y reimpresión. El administrador puede **anular** una venta (motivo obligatorio; queda guardado con su usuario y la fecha). Las ventas **nunca se borran**; las anuladas no cuentan en totales, estadísticas ni cierre. Una venta ya incluida en un cierre de caja no se puede anular (el cierre es un registro cerrado).
- *Productos*, *Categorías* y *Menús y combos* (admin): el precio de un menú se calcula con los precios actuales de sus productos.
- *Personal y usuarios* (admin): crear, editar, activar/desactivar. No puedes quitarte el rol ni desactivarte, y siempre queda un administrador activo.
- *Estadísticas y reportes* (admin): ingresos por día/semana/mes, métodos de pago, productos y menús más vendidos.
- *Cierre de caja* (admin): resumen de las ventas aún sin cerrar, fondo inicial, efectivo esperado (fondo + ventas en efectivo) y diferencia con lo contado. Cada cierre queda guardado y se puede imprimir.
- *Configuración* (admin): datos del negocio, **moneda e impuesto** (ver abajo), ancho de papel e impresora USB.

**Roles**: *Administrador* (usuario «Staff») accede a todo, da descuentos y anula ventas; *Trabajador* solo a Nueva venta y Boletas e historial.

**Seguridad del inicio de sesión**: 5 intentos fallidos seguidos bloquean ese usuario en ese equipo por 5 minutos (el bloqueo queda guardado en la base de datos y sigue vigente aunque se reinicie el servidor). La sesión dura 12 horas (`SESSION_HORAS` para cambiarlo). El administrador de Django (`/admin/`) usa el mismo inicio de sesión y muestra las ventas solo en modo consulta.
Si no es administrador y entra a una sección restringida, ve una página de «sin permiso».

El comprobante es un **documento interno de venta**; no es una boleta electrónica válida ante el SII.

Primera vez (con `iniciar_web.bat` el administrador se pide solo; a mano es así):

```
pip install -r requirements-web.txt
python manage.py migrate
python manage.py createsuperuser          # el primer administrador (la clave no se ve al escribirla)
python manage.py cargar_ejemplo           # productos de ejemplo (opcional)
# o, para traer productos, menús y datos del negocio del programa de escritorio:
python manage.py importar_pos_db ruta\a\pos.db
python manage.py runserver
```

Abre http://localhost:8000, entra y crea a los trabajadores en *Personal y usuarios* (nombre, clave y rol; un
trabajador solo ve *Nueva venta* y *Boletas e historial*). Los datos del negocio (nombre, dirección, IVA, ancho de
papel, impresora) se cambian en *Configuración*.
En Windows también puedes usar `iniciar_web.bat` (se detiene y muestra el error si algo falla, en vez de arrancar a medias).

**Configurar para tu negocio y tu país** (*Configuración → Moneda e impuesto*; nada está fijo a Chile ni a un restaurante)
- *Moneda*: símbolo (`$`, `S/`, `€`, `US$`…), si va antes o después del monto y el separador de miles. Los montos son enteros (sin centavos).
- *Impuesto*: nombre (IVA, IGV, ITBIS, Sales tax…), porcentaje (0 = no mostrar) y si **los precios ya lo incluyen** o **se suma** al precio al cobrar. Cada venta guarda el impuesto con que se hizo: cambiar la configuración después no altera las ventas ni los comprobantes ya emitidos.
- *Identificación fiscal*: el número y cómo se llama en tu país (RUT, NIT, RFC, CUIT, RUC, EIN…).
- Ejemplos (solo ilustran los campos; confirma las reglas de tu país): Chile `$`, IVA 19 % incluido · Perú `S/` después del monto, IGV 18 % incluido · Estados Unidos `$`, Sales tax del estado, **no** incluido.
- *Productos*: cada uno tiene un código (puede ser el de barras o uno propio, hasta 20 caracteres), categoría y una variante opcional; la pantalla de ventas los busca por nombre o por código. Para probar con datos de ejemplo: `python manage.py cargar_ejemplo --tipo cafeteria` (o `minimarket`, `comida-china`).

**Impresión de la boleta**
- *Navegador*: botón "Imprimir", sirve con cualquier impresora instalada (la hoja sale a 58 u 80 mm según Configuración).
- *USB directo (ESC/POS)*: pon el Vendor ID y Product ID en Configuración. Solo funciona si Django corre en el PC que tiene la impresora conectada.

**Uso en el local (modo local, no es un despliegue de producción)**

Doble clic en `iniciar_web.bat`: arranca en modo local con `DEBUG=0` (sin pantallas de error técnicas), crea sola la clave secreta (archivo `.secret_key`, no se sube a GitHub; guárdala junto con tus respaldos), hace un respaldo, aplica migraciones y muestra las direcciones para entrar desde otros aparatos (`http://<IP-del-PC>:8000`).
- **Red del local:** solo se aceptan `localhost`, el nombre y las IP de este computador (se detectan al iniciar; si la IP cambia, reinicia). No se usa `ALLOWED_HOSTS=*`. Para otros nombres: `set ALLOWED_HOSTS=caja.local,192.168.1.50`. Si Windows pregunta por el Firewall, permite solo la red **privada**.
- Sin internet funciona igual: nada depende de servicios externos (internet solo hace falta para instalar).
- Con HTTPS (certificado): `HTTPS=1` y `CSRF_TRUSTED_ORIGINS=https://tu-dominio`.
- **Importante: `runserver` NO es un servidor de producción.** `iniciar_web.bat` lo usa porque es lo más simple para un solo local con pocos aparatos en su red interna, con `DEBUG=0` y las protecciones de esta etapa. No lo presentes ni lo instales como «el sistema de producción» en negocios de terceros ni lo expongas a internet.
- Si más adelante se distribuye a otros negocios, el siguiente paso sería un servidor WSGI. Opción más simple en Windows: **waitress** (Python puro, sin compilar): `pip install waitress` y `waitress-serve --listen=0.0.0.0:8000 config.wsgi:application` (los estáticos ya los sirve WhiteNoise). Ventajas: maneja varias peticiones con hilos estables, no recarga ni vigila archivos y está pensado para servir de verdad. Requisitos: una dependencia más, y arrancarlo como servicio de Windows para que se reinicie solo. **No está implementado**; se hará solo si se aprueba.

**Respaldos y restauración**
- Se crean solos al iniciar el sistema y al cerrar la caja, y a mano en *Configuración → Respaldar ahora* o con `python manage.py respaldar`. Quedan en la carpeta `respaldos/` (los últimos 30). Son copias consistentes aunque el sistema esté en uso.
- **Restaurar** (con el sistema web cerrado): `python manage.py restaurar ultimo` (o la ruta de un archivo). Pide que escribas `RESTAURAR` y, antes de reemplazar nada, guarda una copia de la base actual (`...-antes-de-restaurar.sqlite3`). Antes de reemplazar nada se **valida** el archivo: integridad, tablas y columnas, historial de migraciones coherente (se rechazan las migraciones desconocidas o de una versión más nueva y las incompletas) y se prueba aplicar sus migraciones pendientes en una copia temporal. Un respaldo **antiguo** válido sí se acepta (al iniciar se actualiza solo). Un archivo dañado o ajeno se rechaza sin tocar la base. Si algo falla durante el reemplazo, se recupera sola la base anterior.
  - *PC nuevo o base actual dañada*: también se puede restaurar. Una base dañada queda guardada tal cual como `base-danada-FECHA.sqlite3` en `respaldos/` (no se borra).
- **Copias externas (importante):** la carpeta `respaldos/` está en el mismo computador; si este se daña o lo roban, se pierde todo junto. Copia esa carpeta fuera del PC con regularidad:
  - a un pendrive o disco externo (idealmente uno que se guarde fuera del local), o
  - a una carpeta sincronizada de la nube (Google Drive, OneDrive), o
  - automático en Windows (Programador de tareas, cada noche; ejemplo sin verificar en Windows): `robocopy "C:\ruta\Comida-China\respaldos" "E:\respaldos-pos" /E /XO`
  - Los respaldos contienen ventas y cuentas de usuario: guárdalos donde solo tú accedas.
  - Para recuperar en otro PC: instala el sistema, copia un respaldo y usa `restaurar`.

Pruebas automáticas: `python manage.py test` (en Linux pasan todas; en Windows no se han ejecutado en esta revisión).

**Limitaciones y pendientes (no implementado)**
- Impresión: solo USB directo (ESC/POS) o diálogo del navegador. No hay impresión por red (puerto 9100), prueba de impresión,
  ni apertura de cajón; los acentos dependen del modelo de impresora. No se probó con una impresora real.
- Una venta ya incluida en un cierre no se puede anular ni corregir; falta un mecanismo de **ajuste de ventas cerradas** que
  no modifique la original.
- Solo se registran el usuario y la fecha de las anulaciones y los cierres; el resto de operaciones administrativas
  (usuarios, configuración, productos) no tiene bitácora.
- Genérico por hacer: montos con centavos y cantidades decimales (hoy todo es entero; cambiarlo exige convertir los datos
  existentes), agregar al carro con un lector de códigos de barras (la búsqueda por código existe; el «Enter para agregar» y
  la prueba con un lector real no), más variantes de producto, plantillas de comprobante.
- Rendimiento: las listas grandes (p. ej. `/productos/` sin paginar, filtros por fecha sin índice) se miden bien hasta unos miles
  de ventas; con decenas de miles las estadísticas y el panel tardan más de un segundo.
- Solo interfaz en español. `runserver` es un modo local, no producción (ver arriba).
- No hay inventario, mesas ni estados de pedido (decisión de alcance).

**Pruebas manuales en el navegador** (lo que las pruebas automáticas no pueden ver: el token de cobro guardado en `sessionStorage`)
1. Entra a *Nueva venta*, agrega un producto y elige «Efectivo».
2. Abre las herramientas del navegador (F12) → pestaña *Network* → marca **Offline**.
3. Pulsa *Cobrar*: aparece «No se pudo confirmar si la venta quedó registrada…». En *Application* (Chrome) o *Storage* (Firefox) → *Session Storage* → verás la clave `cobro-pendiente` con un `token`.
4. Recarga la página (F5): la clave `cobro-pendiente` sigue ahí. Desmarca **Offline**, arma el **mismo** pedido y pulsa *Cobrar*: se registra una sola venta (si la primera ya había llegado al servidor, se abre esa misma con el aviso «Este cobro ya estaba registrado»). Revisa en *Boletas e historial* que no hay duplicadas.
5. Repite 1–3, pero antes de cobrar de nuevo **cambia el pedido** (otra cantidad): el `token` guardado cambia (es otra venta).
6. Después de cualquier venta registrada, la clave `cobro-pendiente` desaparece.
7. Un token guardado por otro usuario, o de más de 30 minutos, no se reutiliza.

## Versión de escritorio (LEGADO, congelada)
> `pos.py` ya **no se desarrolla**: no recibe mejoras ni correcciones. Todo lo nuevo (anulaciones, cajeros, respaldos, seguridad, etc.) está solo en la versión web. Se conserva como referencia y para importar sus datos (`python manage.py importar_pos_db pos.db`).

POS sencillo para restaurante (Python + CustomTkinter + SQLite).

### Requisitos
- Python 3.10+
- `pip install -r requirements.txt`

### Ejecutar
- `python pos.py` o doble clic en `iniciar_pos.bat` (Windows)

La base de datos `pos.db` se crea sola la primera vez (con productos de ejemplo).
