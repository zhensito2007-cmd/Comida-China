import sys

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

SIN_ADMINISTRADOR = 3          # código de salida que usa iniciar_web.bat para pedir el primer administrador


class Command(BaseCommand):
    help = "Termina con código 0 si hay un administrador activo y con código 3 si no hay ninguno."

    def handle(self, *args, **opts):
        if not get_user_model().objects.filter(is_active=True, is_staff=True).exists():
            sys.exit(SIN_ADMINISTRADOR)
