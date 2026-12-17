from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.functional import cached_property


class Config(models.Model):
    """Datos del negocio y de la impresora. Hay una sola fila (se edita en /admin)."""
    PAPEL = [("58", "58 mm"), ("80", "80 mm")]

    SEPARADORES = [(".", "Punto (1.500)"), (",", "Coma (1,500)"), (" ", "Espacio (1 500)"), ("", "Ninguno (1500)")]

    nombre_negocio = models.CharField(max_length=80, default="Mi negocio")
    nombre_jefe = models.CharField("Nombre del dueño / jefe", max_length=80, blank=True)
    rut = models.CharField("Número de identificación fiscal", max_length=20, blank=True)
    id_fiscal_etiqueta = models.CharField("Cómo se llama en tu país (RUT, NIT, RFC, CUIT, EIN…)", max_length=12,
                                          default="ID fiscal")
    direccion = models.CharField("Dirección", max_length=120, blank=True)
    telefono = models.CharField("Teléfono", max_length=30, blank=True)
    contacto = models.CharField("Contacto (correo, web o red social)", max_length=120, blank=True)
    mensaje_final = models.CharField(max_length=80, blank=True, default="Gracias por su visita")
    iva_pct = models.DecimalField("Porcentaje del impuesto (0 = no mostrar)", max_digits=4, decimal_places=1, default=19)
    impuesto_nombre = models.CharField("Nombre del impuesto (IVA, IGV, ITBIS, Sales tax…)", max_length=20, default="IVA")
    impuesto_incluido = models.BooleanField("Los precios ya incluyen el impuesto", default=True)
    moneda_simbolo = models.CharField("Símbolo de la moneda", max_length=5, default="$")
    moneda_antes = models.BooleanField("El símbolo va antes del monto ($1.500)", default=True)
    separador_miles = models.CharField("Separador de miles", max_length=1, choices=SEPARADORES, default=".", blank=True)
    papel = models.CharField("Ancho del papel", max_length=2, choices=PAPEL, default="80")
    imp_vid = models.CharField("Impresora USB: Vendor ID (hex)", max_length=8, blank=True)
    imp_pid = models.CharField("Impresora USB: Product ID (hex)", max_length=8, blank=True)
    descuentos_trabajadores = models.BooleanField("Permitir que los trabajadores den descuentos", default=False)

    class Meta:
        verbose_name = "Configuración"
        verbose_name_plural = "Configuración"

    def __str__(self):
        return self.nombre_negocio

    @classmethod
    def actual(cls):
        return cls.objects.first() or cls.objects.create()

    def dinero(self, n, signo=""):
        """1500 -> $1.500 según la moneda configurada (los montos son siempre enteros)."""
        cifras = f"{int(n):,}".replace(",", "\0").replace("\0", self.separador_miles)
        return f"{signo}{self.moneda_simbolo}{cifras}" if self.moneda_antes else f"{signo}{cifras}{self.moneda_simbolo}"

    @property
    def columnas(self):
        return 48 if self.papel == "80" else 32


class Categoria(models.Model):
    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    """Precios en pesos enteros (sin decimales), con IVA incluido."""
    codigo = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=100)
    precio = models.PositiveIntegerField()
    descripcion = models.TextField("Descripción", blank=True)
    categoria = models.ForeignKey(Categoria, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="productos")
    var_nombre = models.CharField("Variante (ej. solo porción)", max_length=60, blank=True)
    var_precio = models.PositiveIntegerField("Precio de la variante", null=True, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["categoria__nombre", "nombre"]

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


METODOS_PAGO = [("efectivo", "Efectivo"), ("debito", "Tarjeta de débito"),
                ("credito", "Tarjeta de crédito"), ("transferencia", "Transferencia")]


class VentaQuerySet(models.QuerySet):
    def vigentes(self):
        """Ventas no anuladas: las únicas que cuentan en totales, estadísticas y cierre."""
        return self.filter(anulada_en__isnull=True)

    def delete(self):
        raise models.ProtectedError("Las ventas no se borran: se anulan (con motivo).", list(self[:1]))


class Venta(models.Model):
    """Un pedido = una boleta. Nunca se borra: si hay un error se anula (con motivo, usuario y fecha)."""
    fecha = models.DateTimeField(auto_now_add=True)
    neto = models.PositiveIntegerField(default=0)
    iva = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    nota = models.CharField("Nota del pedido (mesa, nombre, para llevar...)", max_length=120, blank=True)
    descuento = models.PositiveIntegerField(default=0)   # en pesos; el total ya viene con el descuento aplicado
    metodo_pago = models.CharField(max_length=15, choices=METODOS_PAGO, blank=True)   # vacío = venta anterior sin registro
    impuesto_nombre = models.CharField("Impuesto aplicado a esta venta", max_length=20, blank=True, editable=False)
    impuesto_pct = models.DecimalField(max_digits=4, decimal_places=1, default=0, editable=False)
    impuesto_incluido = models.BooleanField(default=True, editable=False)    # False: el impuesto se sumó al precio
    cierre = models.ForeignKey("Cierre", null=True, blank=True, on_delete=models.PROTECT, related_name="ventas")
    # Identifica el intento de cobro: si el mismo token llega otra vez (doble clic, reintento) se devuelve esta venta
    token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    cajero = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="ventas")          # vacío = venta anterior a este registro
    anulada_en = models.DateTimeField(null=True, blank=True)
    anulada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="ventas_anuladas")
    motivo_anulacion = models.CharField(max_length=200, blank=True)

    objects = VentaQuerySet.as_manager()

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Venta #{self.pk}"

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Las ventas no se borran: se anulan (con motivo).", [self])

    @property
    def anulada(self):
        return self.anulada_en is not None

    @property
    def cajero_nombre(self):
        c = self.cajero
        return (c.first_name or c.username) if c else ""

    @property
    def subtotal_bruto(self):
        return self.total + self.descuento

    @property
    def metodo_nombre(self):
        return self.get_metodo_pago_display() or "Sin registrar"

    @property
    def resumen(self):
        return ", ".join(f"{d.cantidad} × {d.nombre}" for d in self.detalles.all())


class DetalleVenta(models.Model):
    """Se copia nombre y precio: si cambias el producto después, la boleta vieja no cambia."""
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="detalles")
    codigo = models.CharField(max_length=20, blank=True)
    nombre = models.CharField(max_length=140)
    precio = models.PositiveIntegerField()
    cantidad = models.PositiveIntegerField()
    # Si la línea es un menú: se guarda qué contenía al momento de la venta (no cambia si luego se edita el menú)
    menu = models.ForeignKey("Menu", null=True, blank=True, on_delete=models.SET_NULL, related_name="ventas")
    contenido = models.JSONField(default=list, blank=True)   # [{"nombre": "Arroz chaufa", "cantidad": 2}]

    @property
    def subtotal(self):
        return self.precio * self.cantidad

    def contenido_lineas(self):
        """['Arroz chaufa', '2 x Bebida'] con las cantidades ya multiplicadas por los menús vendidos."""
        res = []
        for c in self.contenido:
            q = c["cantidad"] * self.cantidad
            res.append(c["nombre"] if q == 1 else f"{q} x {c['nombre']}")
        return res


class Menu(models.Model):
    """Combo armado con productos existentes. Su precio normal sale siempre de los precios actuales."""
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField("Descripción", blank=True)
    precio_especial = models.PositiveIntegerField("Precio especial (opcional)", null=True, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Menú"

    def __str__(self):
        return self.nombre

    @cached_property
    def analisis(self):
        """Cálculo con los precios de hoy. Si algún precio no es válido, no se entrega un total (None)."""
        lineas, bloqueos, avisos, normal, valido = [], [], [], 0, True
        items = list(self.items.all())
        if not items:
            bloqueos.append("El menú no tiene productos.")
        for it in items:
            unit = it.precio_unitario
            ok = unit is not None and unit >= 1
            if not ok:
                valido = False
                bloqueos.append(f"«{it.nombre_completo}» no tiene un precio válido.")
            else:
                normal += unit * it.cantidad
            if not it.producto.activo:
                bloqueos.append(f"«{it.producto.nombre}» está desactivado.")
            lineas.append({"item": it, "unitario": unit if ok else None, "subtotal": unit * it.cantidad if ok else None})
        normal = normal if (valido and items) else None
        final = self.precio_especial or normal
        if normal is not None and self.precio_especial and self.precio_especial > normal:
            avisos.append("El precio especial es mayor que la suma actual de los productos.")
        ahorro = normal - self.precio_especial if normal and self.precio_especial and normal > self.precio_especial else 0
        return {"lineas": lineas, "normal": normal, "final": final, "ahorro": ahorro,
                "bloqueos": list(dict.fromkeys(bloqueos)), "avisos": avisos,
                "vendible": self.activo and not bloqueos and final is not None}


class MenuItem(models.Model):
    menu = models.ForeignKey(Menu, on_delete=models.CASCADE, related_name="items")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name="en_menus")
    variante = models.BooleanField("Usar la variante del producto", default=False)
    cantidad = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["menu", "producto", "variante"], name="menu_item_unico")]

    @property
    def precio_unitario(self):
        if self.variante:
            return self.producto.var_precio if self.producto.var_nombre else None
        return self.producto.precio

    @property
    def nombre_completo(self):
        return f"{self.producto.nombre} ({self.producto.var_nombre})" if self.variante else self.producto.nombre


class Cierre(models.Model):
    """Cierre de caja: foto del período (las ventas sin cierre) en el momento de cerrar."""
    creado = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    desde = models.DateTimeField()
    hasta = models.DateTimeField()
    n_ventas = models.PositiveIntegerField()
    total = models.PositiveIntegerField()
    descuentos = models.PositiveIntegerField(default=0)
    por_metodo = models.JSONField(default=list)           # [{"clave", "nombre", "n", "total"}]
    fondo_inicial = models.PositiveIntegerField(default=0)
    efectivo_esperado = models.PositiveIntegerField()      # fondo inicial + ventas en efectivo
    efectivo_contado = models.PositiveIntegerField(null=True, blank=True)
    nota = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Cierre #{self.pk}"

    @property
    def diferencia(self):
        return None if self.efectivo_contado is None else self.efectivo_contado - self.efectivo_esperado


class BloqueoLogin(models.Model):
    """Intentos fallidos de inicio de sesión por usuario+equipo. Se guarda en la base de datos para que el
    bloqueo siga vigente aunque se reinicie el servidor."""
    clave = models.CharField(max_length=200, unique=True)      # «usuario|IP»
    fallos = models.PositiveIntegerField(default=0)
    ultimo_fallo = models.DateTimeField(default=timezone.now)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.clave


class Impresora(models.Model):
    """Una impresora configurada. Permite varias; una puede ser la predeterminada.

    `backend` es el transporte (clave registrada en caja.impresoras.base), `protocolo` el lenguaje que habla la impresora
    (clave de caja.impresoras.renderizadores) y `parametros` lo que necesite ese backend (p. ej. {"vid": "0x04b8"}).
    No se asume ningún modelo concreto: cada dato es lo que se configure."""
    CODIFICACIONES = [("cp437", "CP437"), ("cp850", "CP850"), ("cp858", "CP858 (con €)"), ("cp1252", "Windows-1252")]

    nombre = models.CharField(max_length=80)
    backend = models.CharField("Tipo de conexión", max_length=30)
    protocolo = models.CharField("Lenguaje de la impresora", max_length=20, default="escpos")
    parametros = models.JSONField(default=dict, blank=True)
    columnas = models.PositiveSmallIntegerField("Caracteres por línea", default=32,
                                                validators=[MinValueValidator(16), MaxValueValidator(96)])
    codificacion = models.CharField("Página de códigos", max_length=10, choices=CODIFICACIONES, default="cp858")
    escpos_pagina = models.PositiveSmallIntegerField("Número ESC/POS de la página (vacío = el habitual)", null=True,
                                                     blank=True, validators=[MaxValueValidator(255)])
    cortar = models.BooleanField("Cortar el papel al terminar", default=True)
    activa = models.BooleanField(default=True)
    predeterminada = models.BooleanField(default=False)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "impresoras"
        constraints = [models.UniqueConstraint(fields=["predeterminada"], condition=models.Q(predeterminada=True),
                                               name="una_sola_impresora_predeterminada")]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.predeterminada:       # solo una predeterminada: se quita de las demás en la misma transacción
                Impresora.objects.exclude(pk=self.pk).filter(predeterminada=True).update(predeterminada=False)
            super().save(*args, **kwargs)

    @classmethod
    def predeterminada_actual(cls):
        return cls.objects.filter(predeterminada=True).first()

    def perfil(self):
        from .impresoras.renderizadores import PerfilImpresion
        return PerfilImpresion(columnas=self.columnas, codificacion=self.codificacion, escpos_pagina=self.escpos_pagina,
                               cortar=self.cortar)


class TrabajoImpresion(models.Model):
    """Registro de cada intento de impresión. Es independiente de la venta: que falle no la afecta ni la modifica.

    `estado` dice hasta dónde se llegó y nada más (ver caja.impresoras.resultados): «enviado» no significa «impreso»."""
    ESTADOS = [("pendiente", "En curso"), ("enviado", "Enviado a la impresora"),
               ("aceptado_spooler", "Aceptado por el sistema de impresión"), ("confirmado", "Impresión confirmada"),
               ("error", "Error")]

    venta = models.ForeignKey(Venta, null=True, blank=True, on_delete=models.PROTECT, related_name="trabajos_impresion")
    impresora = models.ForeignKey(Impresora, null=True, blank=True, on_delete=models.SET_NULL, related_name="trabajos")
    impresora_nombre = models.CharField(max_length=80, blank=True)       # copia: el historial sobrevive a la impresora
    backend = models.CharField(max_length=30, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    finalizado = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")
    reimpresion = models.BooleanField(default=False)
    clave = models.CharField("Clave anti-duplicado", max_length=64, null=True, blank=True, unique=True, editable=False)
    codigo_error = models.CharField(max_length=30, blank=True)
    mensaje = models.CharField(max_length=300, blank=True)               # lo que se le muestra a la persona
    detalle = models.TextField(blank=True)                               # técnico: para diagnosticar
    referencia = models.CharField(max_length=80, blank=True)             # p. ej. n.º de trabajo del spooler
    reintentable = models.BooleanField(default=False)

    class Meta:
        ordering = ["-id"]
        verbose_name_plural = "trabajos de impresión"
        constraints = [
            # La primera impresión de una venta en una impresora no se duplica mientras no haya fallado. Las
            # reimpresiones son siempre explícitas (reimpresion=True) y no entran en esta regla.
            models.UniqueConstraint(fields=["venta", "impresora"], name="una_primera_impresion_por_venta",
                                    condition=models.Q(reimpresion=False) & ~models.Q(estado="error")),
        ]

    def __str__(self):
        return f"Impresión #{self.pk} ({self.estado})"
