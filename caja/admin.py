from django.contrib import admin

from .models import Categoria, Config, DetalleVenta, Producto, Venta


@admin.register(Config)
class ConfigAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Config.objects.exists()


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    search_fields = ["nombre"]


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ["codigo", "nombre", "precio", "categoria", "activo"]
    list_filter = ["categoria", "activo"]
    search_fields = ["codigo", "nombre"]
    list_editable = ["precio", "activo"]


class SoloLectura:
    """Las ventas son un registro contable: en el administrador de Django solo se consultan.
    Para corregir un error se usa «Anular venta» (con motivo) en el sistema."""
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class DetalleInline(SoloLectura, admin.TabularInline):
    model = DetalleVenta
    extra = 0


@admin.register(Venta)
class VentaAdmin(SoloLectura, admin.ModelAdmin):
    list_display = ["id", "fecha", "total", "metodo_pago", "cajero", "anulada_en"]
    date_hierarchy = "fecha"
    inlines = [DetalleInline]
