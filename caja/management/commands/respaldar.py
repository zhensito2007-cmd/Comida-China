from django.core.management.base import BaseCommand, CommandError

from caja import respaldos


class Command(BaseCommand):
    requires_system_checks = []     # las verificaciones abren la base: con una base dañada ni arrancaría
    help = "Crea un respaldo de la base de datos en la carpeta «respaldos» (se conservan los últimos 30)."

    def add_arguments(self, parser):
        parser.add_argument("--motivo", default="manual", help="Texto corto que va en el nombre del archivo")

    def handle(self, *args, motivo, **opts):
        if not respaldos.hay_base():
            self.stdout.write("Aún no hay base de datos: no hay nada que respaldar.")
            return
        try:
            ruta = respaldos.crear_respaldo("".join(c for c in motivo if c.isalnum() or c == "-") or "manual")
        except respaldos.ErrorRespaldo as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f"Respaldo creado: {ruta}"))
