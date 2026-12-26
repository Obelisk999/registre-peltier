from . import parametres


def registre(request):
    """Disponible dans toutes les pages."""
    return {"destination": parametres.DESTINATION}
