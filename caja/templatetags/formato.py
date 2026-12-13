from django import template

from caja.models import Config

register = template.Library()


@register.filter
def peso(valor, config=None):
    """25500 -> $25.500 según la moneda configurada (mismo formato que el comprobante). Uso: {{ x|peso:config_negocio }}"""
    try:
        return (config or Config()).dinero(round(float(valor)))
    except (TypeError, ValueError):
        return ""
