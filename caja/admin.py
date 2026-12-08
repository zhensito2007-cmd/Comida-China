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


class DetalleInline(admin.TabularInline):
    model = DetalleVenta
    extra = 0


@admin.register(Venta)
class VentaAdmin(admin.ModelAdmin):
    list_display = ["id", "fecha", "total", "nota"]
    date_hierarchy = "fecha"
    inlines = [DetalleInline]
