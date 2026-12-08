from django import template

from caja.boleta import fmt

register = template.Library()


@register.filter
def peso(valor):
    """25500 -> $25.500 (mismo formato que la boleta)."""
    try:
        return "$" + fmt(round(float(valor)))
    except (TypeError, ValueError):
        return ""
