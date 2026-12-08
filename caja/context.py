from .models import Config


def negocio(request):
    """Nombre del negocio disponible en todas las plantillas (barra lateral)."""
    if request.user.is_authenticated:
        return {"negocio": Config.actual().nombre_negocio}
    return {}
