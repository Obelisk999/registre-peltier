"""Qui peut entrer sur le site.

- L'administratrice : nom d'utilisateur et mot de passe.
- Les tablettes : aucun mot de passe. L'administratrice autorise chaque appareil une fois,
  avec un QR code qui ne sert qu'une fois et expire vite (PASSWORD_RESET_TIMEOUT).
"""
import datetime

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import EssaiConnexion

ESSAIS_PERMIS = 10
DUREE_BLOCAGE = datetime.timedelta(minutes=15)
DUREE_TABLETTE = 365 * 24 * 60 * 60  # secondes, repoussée chaque jour d'utilisation


class LienTablette(PasswordResetTokenGenerator):
    """Lien signé. Il dépend de last_login et du mot de passe : il meurt dès qu'il a servi."""
    key_salt = "registre.acces.LienTablette"


liens = LienTablette()


def _essais(nom):
    return EssaiConnexion.objects.filter(nom=(nom or "").lower()[:150], quand__gt=timezone.now() - DUREE_BLOCAGE)


def est_bloque(nom):
    return _essais(nom).count() >= ESSAIS_PERMIS


class ConnexionAdmin(ModelBackend):
    """Le mot de passe n'ouvre que les comptes du bureau. Vaut aussi pour la page /admin/."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None or est_bloque(username):
            return None
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None and user.is_staff:
            _essais(username).delete()
            return user
        EssaiConnexion.objects.filter(quand__lte=timezone.now() - DUREE_BLOCAGE).delete()
        EssaiConnexion.objects.create(nom=username.lower()[:150])
        return None


class FormulaireConnexion(AuthenticationForm):
    def get_invalid_login_error(self):
        if est_bloque(self.cleaned_data.get("username")):
            return ValidationError("Trop d’essais. Attendez 15 minutes avant de recommencer.")
        return ValidationError("Nom d’utilisateur ou mot de passe incorrect.")


class TabletteToujoursConnectee:
    """Une tablette utilisée reste autorisée : sa session est prolongée une fois par jour."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not request.user.is_staff:
            jour = str(timezone.localdate())
            if request.session.get("prolongee") != jour:
                request.session["prolongee"] = jour
                request.session.set_expiry(DUREE_TABLETTE)
        return self.get_response(request)
