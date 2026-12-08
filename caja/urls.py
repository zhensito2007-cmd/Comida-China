from django.urls import path

from . import views

urlpatterns = [
    path("", views.panel, name="panel"),
    path("venta/", views.venta, name="venta"),
    path("venta/crear/", views.crear_venta, name="crear_venta"),
    path("boleta/<int:pk>/", views.boleta, name="boleta"),
    path("boleta/<int:pk>/imprimir/", views.imprimir_usb, name="imprimir_usb"),
    path("historial/", views.historial, name="historial"),
]
