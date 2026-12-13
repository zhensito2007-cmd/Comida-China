from .models import Config


def negocio(request):
    """Configuración del negocio disponible en todas las plantillas: nombre, formato de moneda (también para el JS)."""
    c = Config.actual()
    return {"negocio": c.nombre_negocio, "config_negocio": c,
            "moneda_js": {"simbolo": c.moneda_simbolo, "antes": c.moneda_antes, "separador": c.separador_miles,
                          "impuesto": {"nombre": c.impuesto_nombre, "pct10": int(c.iva_pct * 10), "incluido": c.impuesto_incluido}}}
