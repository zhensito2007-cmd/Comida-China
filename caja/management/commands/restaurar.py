from django.core.management.base import BaseCommand, CommandError

from caja import respaldos


class Command(BaseCommand):
    requires_system_checks = []     # las verificaciones abren la base: con una base dañada ni arrancaría
    help = "Restaura la base de datos desde un respaldo. Antes guarda una copia de la base actual."

    def add_arguments(self, parser):
        parser.add_argument("archivo", help="Ruta del respaldo, o «ultimo» para el más reciente")
        parser.add_argument("--si", action="store_true", help="No pedir confirmación (para scripts)")

    def handle(self, *args, archivo, si, **opts):
        if archivo == "ultimo":
            lista = respaldos.listar()
            if not lista:
                raise CommandError("No hay respaldos en la carpeta «respaldos».")
            archivo = lista[0]["ruta"]
        if not si:
            self.stdout.write(self.style.WARNING(
                f"Se reemplazará TODA la base actual (ventas, productos, usuarios) por:\n  {archivo}\n"
                "Antes se guardará una copia de la base actual. Cierra el sistema web antes de continuar."))
            if input("Escribe RESTAURAR para continuar: ").strip() != "RESTAURAR":
                raise CommandError("Cancelado. No se cambió nada.")
        try:
            seguridad = respaldos.restaurar(archivo)
        except respaldos.ErrorRespaldo as e:
            raise CommandError(str(e))
        if seguridad:
            self.stdout.write(f"Copia de seguridad de la base anterior: {seguridad}")
        self.stdout.write(self.style.SUCCESS("Base restaurada. Inicia el sistema de nuevo (aplicará las migraciones pendientes)."))
