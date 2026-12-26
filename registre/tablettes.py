"""Page « Tablettes » : autoriser un appareil, le remplacer, le retirer."""
import uuid

import segno
from django import forms
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .acces import liens
from .views import reserve_admin


class NomTablette(forms.Form):
    nom = forms.CharField(max_length=60)

    def clean_nom(self):
        nom = " ".join(self.cleaned_data["nom"].split())
        if _tablettes().filter(first_name__iexact=nom).exists():
            raise forms.ValidationError("Une tablette porte déjà ce nom.")
        return nom


def _tablettes():
    return User.objects.filter(is_staff=False, is_superuser=False)


@reserve_admin
def tablettes(request):
    if request.method == "POST":
        formulaire = NomTablette(request.POST)
        if formulaire.is_valid():
            tablette = User(username=f"tablette-{uuid.uuid4().hex[:12]}", first_name=formulaire.cleaned_data["nom"])
            tablette.set_unusable_password()
            tablette.save()
            return redirect("qr_tablette", id=tablette.pk)
        messages.error(request, " ".join(formulaire.errors["nom"]))
        return redirect("tablettes")
    return render(request, "registre/tablettes.html", {"tablettes": _tablettes().order_by("first_name", "username")})


@reserve_admin
@never_cache
def qr_tablette(request, id):
    tablette = get_object_or_404(_tablettes(), pk=id)
    if tablette.last_login:  # déjà reliée : il faut passer par « Nouveau QR code »
        messages.success(request, f"{tablette.first_name or tablette.username} : tablette autorisée.")
        return redirect("tablettes")
    lien = request.build_absolute_uri(reverse("activer_tablette", args=[tablette.pk, liens.make_token(tablette)]))
    image = segno.make(lien, error="m", micro=False).svg_inline(omitsize=True, border=4, light="#fff")
    return render(request, "registre/qr_tablette.html", {"tablette": tablette, "lien": lien, "image": mark_safe(image)})


@reserve_admin
@require_POST
def relier_tablette(request, id):
    """Nouveau QR code : l'ancien appareil est déconnecté et les anciens liens ne marchent plus."""
    tablette = get_object_or_404(_tablettes(), pk=id)
    tablette.set_unusable_password()
    tablette.last_login = None
    tablette.is_active = True
    tablette.save()
    return redirect("qr_tablette", id=id)


@reserve_admin
@require_POST
def retirer_tablette(request, id):
    tablette = get_object_or_404(_tablettes(), pk=id)
    nom = tablette.first_name or tablette.username
    tablette.delete()
    messages.success(request, f"{nom} : accès retiré.")
    return redirect("tablettes")


@never_cache
def activer_tablette(request, id, jeton):
    """Ouverte sur la tablette. Rien n'est activé sans toucher le bouton : l'aperçu d'un lien ne le consomme pas."""
    tablette = _tablettes().filter(pk=id, is_active=True).first()
    if tablette is None or not liens.check_token(tablette, jeton):
        return render(request, "registre/activer_tablette.html", status=410)
    if request.method == "POST":
        # Une seule requête peut faire passer last_login de vide à rempli.
        if not _tablettes().filter(pk=id, last_login=None).update(last_login=timezone.now()):
            return render(request, "registre/activer_tablette.html", status=410)
        login(request, tablette)
        messages.success(request, "Tablette autorisée. Vous pouvez commencer.")
        return redirect("accueil")
    return render(request, "registre/activer_tablette.html", {"tablette": tablette})
