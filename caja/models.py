from django.db import models


class Config(models.Model):
    """Datos del negocio y de la impresora. Hay una sola fila (se edita en /admin)."""
    PAPEL = [("58", "58 mm"), ("80", "80 mm")]

    nombre_negocio = models.CharField(max_length=80, default="Mi Restaurante")
    nombre_jefe = models.CharField("Nombre del dueño / jefe", max_length=80, blank=True)
    rut = models.CharField(max_length=20, blank=True)
    direccion = models.CharField("Dirección", max_length=120, blank=True)
    telefono = models.CharField("Teléfono", max_length=30, blank=True)
    mensaje_final = models.CharField(max_length=80, blank=True, default="Gracias por su visita")
    iva_pct = models.DecimalField("IVA % incluido en los precios (0 = no mostrar)",
                                  max_digits=4, decimal_places=1, default=19)
    papel = models.CharField("Ancho del papel", max_length=2, choices=PAPEL, default="80")
    imp_vid = models.CharField("Impresora USB: Vendor ID (hex)", max_length=8, blank=True)
    imp_pid = models.CharField("Impresora USB: Product ID (hex)", max_length=8, blank=True)

    class Meta:
        verbose_name = "Configuración"
        verbose_name_plural = "Configuración"

    def __str__(self):
        return self.nombre_negocio

    @classmethod
    def actual(cls):
        return cls.objects.first() or cls.objects.create()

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


class Venta(models.Model):
    """Un pedido = una boleta."""
    fecha = models.DateTimeField(auto_now_add=True)
    neto = models.PositiveIntegerField(default=0)
    iva = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    nota = models.CharField("Nota del pedido (mesa, nombre, para llevar...)", max_length=120, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Boleta #{self.pk}"


class DetalleVenta(models.Model):
    """Se copia nombre y precio: si cambias el producto después, la boleta vieja no cambia."""
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="detalles")
    codigo = models.CharField(max_length=20, blank=True)
    nombre = models.CharField(max_length=140)
    precio = models.PositiveIntegerField()
    cantidad = models.PositiveIntegerField()

    @property
    def subtotal(self):
        return self.precio * self.cantidad
