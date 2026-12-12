"""Inicio de sesión: límite de intentos fallidos con bloqueo temporal que sobrevive a reinicios del servidor."""
import math
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.utils import timezone

from .models import BloqueoLogin

MAX_INTENTOS = getattr(settings, "LOGIN_MAX_INTENTOS", 5)
MINUTOS_BLOQUEO = getattr(settings, "LOGIN_BLOQUEO_MINUTOS", 5)
OLVIDAR_FALLOS = timedelta(minutes=15)       # fallos sueltos y antiguos no cuentan


def _clave(request):
    usuario = request.POST.get("username", "").strip().lower()[:100]
    return f"{usuario}|{request.META.get('REMOTE_ADDR', '')}"      # no se confía en cabeceras reenviadas


def minutos_de_espera(clave):
    b = BloqueoLogin.objects.filter(clave=clave, bloqueado_hasta__gt=timezone.now()).first()
    return math.ceil((b.bloqueado_hasta - timezone.now()).total_seconds() / 60) if b else 0


def registrar_fallo(clave):
    """Suma un fallo; al llegar al máximo bloquea. Devuelve los minutos de bloqueo (0 si aún no)."""
    ahora = timezone.now()
    with transaction.atomic():
        BloqueoLogin.objects.filter(ultimo_fallo__lt=ahora - timedelta(days=1)).delete()   # limpieza
        b, _ = BloqueoLogin.objects.get_or_create(clave=clave)
        if b.ultimo_fallo < ahora - OLVIDAR_FALLOS or (b.bloqueado_hasta and b.bloqueado_hasta <= ahora):
            b.fallos, b.bloqueado_hasta = 0, None            # lo anterior ya venció
        b.fallos += 1
        b.ultimo_fallo = ahora
        if b.fallos >= MAX_INTENTOS:
            b.bloqueado_hasta = ahora + timedelta(minutes=MINUTOS_BLOQUEO)
        b.save()
    return minutos_de_espera(clave)


def registrar_exito(clave):
    BloqueoLogin.objects.filter(clave=clave).delete()


class LoginSeguro(LoginView):
    template_name = "caja/login.html"

    def _bloqueado(self, minutos):
        return (f"Demasiados intentos fallidos. Por seguridad este acceso queda bloqueado {minutos} "
                f"minuto{'s' if minutos != 1 else ''}. Vuelve a intentarlo después.")

    def post(self, request, *args, **kwargs):
        espera = minutos_de_espera(_clave(request))
        if espera:       # aunque la clave sea correcta, no se prueba nada mientras dure el bloqueo
            ctx = self.get_context_data(form=self.get_form(), bloqueo=self._bloqueado(espera))
            return self.render_to_response(ctx, status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        registrar_exito(_clave(self.request))
        return super().form_valid(form)

    def form_invalid(self, form):
        espera = registrar_fallo(_clave(self.request))
        ctx = self.get_context_data(form=form, bloqueo=self._bloqueado(espera) if espera else "")
        return self.render_to_response(ctx, status=429 if espera else 200)
