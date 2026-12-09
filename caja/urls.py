from django.urls import path

from . import views

urlpatterns = [
    path("", views.panel, name="panel"),
    path("venta/", views.venta, name="venta"),
    path("venta/crear/", views.crear_venta, name="crear_venta"),
    path("boleta/<int:pk>/", views.boleta, name="boleta"),
    path("boleta/<int:pk>/imprimir/", views.imprimir_usb, name="imprimir_usb"),
    path("productos/", views.productos, name="productos"),
    path("productos/nuevo/", views.producto_form, name="producto_nuevo"),
    path("productos/<int:pk>/editar/", views.producto_form, name="producto_editar"),
    path("productos/<int:pk>/estado/", views.producto_estado, name="producto_estado"),
    path("productos/<int:pk>/eliminar/", views.producto_eliminar, name="producto_eliminar"),
    path("categorias/", views.categorias, name="categorias"),
    path("categorias/nueva/", views.categoria_form, name="categoria_nueva"),
    path("categorias/<int:pk>/editar/", views.categoria_form, name="categoria_editar"),
    path("categorias/<int:pk>/eliminar/", views.categoria_eliminar, name="categoria_eliminar"),
    path("menus/", views.menus, name="menus"),
    path("menus/nuevo/", views.menu_form, name="menu_nuevo"),
    path("menus/<int:pk>/editar/", views.menu_form, name="menu_editar"),
    path("menus/<int:pk>/duplicar/", views.menu_duplicar, name="menu_duplicar"),
    path("menus/<int:pk>/estado/", views.menu_estado, name="menu_estado"),
    path("menus/<int:pk>/eliminar/", views.menu_eliminar, name="menu_eliminar"),
    path("historial/", views.historial, name="historial"),
]
