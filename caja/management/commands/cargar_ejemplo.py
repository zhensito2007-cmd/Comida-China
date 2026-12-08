from django.core.management.base import BaseCommand

from caja.models import Categoria, Config, Producto

EJEMPLO = [
    ("001", "Colación del día", 3500, "Colaciones"),
    ("002", "Rollito primavera", 1500, "Aperitivos"),
    ("003", "Wantán frito", 2000, "Aperitivos"),
    ("004", "Arroz chaufa", 4500, "Menú"),
    ("005", "Chapsui de pollo", 5000, "Menú"),
    ("006", "Té", 1000, "Bebidas"),
    ("007", "Bebida", 1500, "Bebidas"),
]


class Command(BaseCommand):
    help = "Carga los mismos productos de ejemplo que trae pos.py."

    def handle(self, *args, **opts):
        Config.actual()
        for cod, nom, precio, cat in EJEMPLO:
            c, _ = Categoria.objects.get_or_create(nombre=cat)
            Producto.objects.get_or_create(codigo=cod, defaults={"nombre": nom, "precio": precio, "categoria": c})
        self.stdout.write(self.style.SUCCESS("Productos de ejemplo cargados."))
