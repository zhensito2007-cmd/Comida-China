from django.core.management.base import BaseCommand

from caja.models import Categoria, Config, Producto

# (código, nombre, precio entero, categoría). Solo son ejemplos para probar el sistema: edítalos o bórralos.
EJEMPLOS = {
    "comida-china": [
        ("001", "Colación del día", 3500, "Colaciones"),
        ("002", "Rollito primavera", 1500, "Aperitivos"),
        ("003", "Wantán frito", 2000, "Aperitivos"),
        ("004", "Arroz chaufa", 4500, "Menú"),
        ("005", "Chapsui de pollo", 5000, "Menú"),
        ("006", "Té", 1000, "Bebidas"),
        ("007", "Bebida", 1500, "Bebidas"),
    ],
    "cafeteria": [
        ("C01", "Espresso", 1800, "Café"),
        ("C02", "Cappuccino", 2500, "Café"),
        ("C03", "Latte", 2800, "Café"),
        ("C04", "Té", 1500, "Té e infusiones"),
        ("C05", "Croissant", 2200, "Panadería"),
        ("C06", "Sándwich de jamón y queso", 3800, "Sándwiches"),
        ("C07", "Jugo natural", 2600, "Bebidas frías"),
    ],
    "minimarket": [
        ("M001", "Agua mineral 500 ml", 900, "Bebidas"),
        ("M002", "Bebida cola 1,5 L", 2200, "Bebidas"),
        ("M003", "Pan de molde", 2400, "Panadería"),
        ("M004", "Leche entera 1 L", 1300, "Lácteos"),
        ("M005", "Huevos (docena)", 3600, "Abarrotes"),
        ("M006", "Arroz 1 kg", 1800, "Abarrotes"),
        ("M007", "Papas fritas", 1500, "Snacks"),
    ],
}


class Command(BaseCommand):
    help = "Carga productos de ejemplo para probar el sistema (no borra ni cambia los que ya existan)."

    def add_arguments(self, parser):
        parser.add_argument("--tipo", choices=sorted(EJEMPLOS), default="comida-china",
                            help="Tipo de negocio de los ejemplos (por defecto comida-china)")

    def handle(self, *args, tipo, **opts):
        Config.actual()
        for cod, nom, precio, cat in EJEMPLOS[tipo]:
            c, _ = Categoria.objects.get_or_create(nombre=cat)
            Producto.objects.get_or_create(codigo=cod, defaults={"nombre": nom, "precio": precio, "categoria": c})
        self.stdout.write(self.style.SUCCESS(f"Productos de ejemplo ({tipo}) cargados."))
