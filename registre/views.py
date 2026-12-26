import csv
import datetime
import json
import logging
import os
import uuid
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from . import parametres, services
from .fiches import FICHES
from .models import Tournee

logger = logging.getLogger(__name__)
LIGNES = [f"{code}s" for code in FICHES]


def reserve_admin(vue):
    """Pages du bureau : comptes avec « Statut équipe » seulement."""
    @wraps(vue)
    @login_required
    def protegee(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return vue(request, *args, **kwargs)
    return protegee


def _erreur(message, statut):
    return JsonResponse({"ok": False, "message": message}, status=statut)


def _date_ou_404(valeur):
    try:
        jour = parse_date(valeur or "")
    except ValueError:
        jour = None
    if jour is None:
        raise Http404
    return jour


def _verifier(user, tournee):
    """Un agent ne touche qu'aux tournées d'aujourd'hui et d'hier ; l'administratrice à toutes."""
    if user.is_staff:
        return
    jour, actuel = tournee.date_tournee, services.aujourdhui()
    if jour is None or not actuel - datetime.timedelta(days=1) <= jour <= actuel:
        raise PermissionDenied


def _retour(user, tournee):
    return reverse("tournee" if user.is_staff else "saisie_tournee", args=[tournee.pk])


@login_required
def accueil(request):
    if request.user.is_staff:
        return _page_jour(request, services.aujourdhui())
    return saisie(request)


# ---------- Tablettes ----------

@login_required
def saisie(request):
    ouverte = services.tournee_ouverte()
    if ouverte:
        return _page_tournee(request, ouverte)
    jour = services.aujourdhui()
    recentes = Tournee.objects.filter(date_tournee__range=(jour - datetime.timedelta(days=1), jour)).order_by("-pk")
    return render(request, "registre/depart.html", {"jour": jour, "recentes": recentes})


def _page_tournee(request, tournee):
    return render(request, "registre/saisie.html", {
        **services.etages(tournee), "tournee": tournee,
        "chargements": tournee.chargements.all(), "transports": tournee.transports.all()})


@login_required
def saisie_tournee(request, id):
    tournee = get_object_or_404(Tournee, pk=id)
    _verifier(request.user, tournee)
    return _page_tournee(request, tournee)


@login_required
@require_POST
def commencer(request):
    return redirect("saisie_tournee", id=services.commencer_tournee().pk)


@login_required
@require_POST
def terminer(request, id):
    tournee = get_object_or_404(Tournee, pk=id)
    _verifier(request.user, tournee)
    services.terminer_tournee(tournee)
    messages.success(request, f"Tournée n° {tournee.pk} terminée.")
    return redirect("saisie")


@login_required
def nouvelle_fiche(request, id, type):
    tournee = get_object_or_404(Tournee, pk=id)
    _verifier(request.user, tournee)
    maintenant = timezone.now()
    initial = {"service_zone": request.GET.get("service", "")[:100],
               "date_heure": maintenant, "date_depart": maintenant}
    return _page_fiche(request, type, tournee, initial=initial)


@login_required
def fiche(request, type, id):
    ligne = get_object_or_404(type.modele.objects.select_related("tournee"), pk=id)
    _verifier(request.user, ligne.tournee)
    return _page_fiche(request, type, ligne.tournee, ligne)


def _page_fiche(request, type, tournee, ligne=None, initial=None):
    champs = services.champs_a_afficher(type, ligne, initial)
    # Le service choisi sur l'écran précédent sert de titre : inutile de le redemander.
    service = next((c["valeur"] for c in champs if c["nom"] == "service_zone"), "")
    if service:
        champs = [c for c in champs if c["nom"] != "service_zone"]
    return render(request, "registre/fiche.html", {
        "fiche": type, "tournee": tournee, "ligne": ligne, "champs": champs, "service": service,
        "jeton": uuid.uuid4(), "retour": _retour(request.user, tournee),
        "note": parametres.NOTE if type.code == "transport" else ""})


@login_required
@require_POST
def enregistrer(request):
    try:
        donnees = json.loads(request.body)
        type_fiche = FICHES[donnees.get("type")]
        identifiant = int(donnees.get("id") or 0)
        numero = int(donnees.get("tournee") or 0)
    except (ValueError, TypeError, AttributeError, KeyError):
        return _erreur("Données invalides", 400)

    ligne = None
    if identifiant:
        ligne = type_fiche.modele.objects.select_related("tournee").filter(pk=identifiant).first()
        if ligne is None:
            return _erreur("Cet enregistrement n'existe plus.", 404)
        tournee = ligne.tournee
    else:
        tournee = Tournee.objects.filter(pk=numero).first()
        if tournee is None:
            return _erreur("Cette tournée n'existe plus.", 404)
    try:
        _verifier(request.user, tournee)
    except PermissionDenied:
        return _erreur("Cette tournée est trop ancienne. Demandez à la responsable de la corriger.", 403)
    try:
        resultat = services.enregistrer_ligne(type_fiche, donnees, tournee, ligne)
    except ValidationError as erreur:
        return _erreur(" ".join(erreur.messages), 400)
    except Exception:
        # Le détail reste dans les logs du serveur, pas dans le navigateur.
        logger.exception("Échec de l'enregistrement d'une ligne")
        return _erreur("Le serveur n'a pas pu enregistrer. Réessayez.", 500)
    messages.success(request, f"{getattr(resultat, 'service_zone', '') or type_fiche.titre} : enregistré.")
    return JsonResponse({"ok": True, "id": resultat.pk, "retour": _retour(request.user, tournee)})


# ---------- Bureau de l'administratrice ----------

def _page_jour(request, jour):
    actuel = services.aujourdhui()
    tournees = list(Tournee.objects.filter(date_tournee=jour).order_by("pk").prefetch_related(*LIGNES))
    for t in tournees:
        t.tableaux = services.tableaux(t)
    return render(request, "registre/jour.html", {
        "tournees": tournees, "bilan": services.bilan(tournees), "jour": jour, "aujourdhui": actuel,
        "veille": jour - datetime.timedelta(days=1) if jour > datetime.date.min else None,
        "lendemain": jour + datetime.timedelta(days=1) if jour < actuel else None})


@reserve_admin
def jour(request, date=None):
    if date is None:  # champ « Aller à une date »
        return redirect("jour", date=_date_ou_404(request.GET.get("date")))
    return _page_jour(request, _date_ou_404(date))


@reserve_admin
def tournee(request, id):
    objet = get_object_or_404(Tournee.objects.prefetch_related(*LIGNES), pk=id)
    if request.method == "POST":
        try:
            services.modifier_tournee(objet, request.POST)
        except ValidationError as erreur:
            messages.error(request, " ".join(erreur.messages))
        else:
            objet.save()
            messages.success(request, "Tournée enregistrée.")
        return redirect("tournee", id=id)
    objet.tableaux = services.tableaux(objet)
    return render(request, "registre/tournee.html", {"t": objet, "detail": True})


@reserve_admin
def liste(request):
    recherche = request.GET.get("q", "").strip()
    contexte = {"recherche": recherche}
    if recherche:
        contexte["resultats"] = services.chercher(recherche)
    else:
        tournees = Tournee.objects.annotate(
            **{f"nb_{nom}": Count(nom, distinct=True) for nom in LIGNES}).order_by(*Tournee._meta.ordering)
        contexte["page"] = Paginator(tournees, 31).get_page(request.GET.get("page"))
    return render(request, "registre/liste.html", contexte)


@reserve_admin
@require_POST
def supprimer(request, id):
    get_object_or_404(Tournee, pk=id).delete()
    messages.success(request, f"Tournée n° {id} supprimée.")
    return redirect("liste")


@reserve_admin
@require_POST
def supprimer_ligne(request, type, id):
    ligne = get_object_or_404(type.modele, pk=id)
    ligne.delete()
    messages.success(request, f"{type.titre} : ligne supprimée.")
    return redirect("tournee", id=ligne.tournee_id)


@reserve_admin
def donnees(request):
    return render(request, "registre/donnees.html", {
        "stockage": services.stockage(),
        "fiches": FICHES.values(),
        "en_ligne": bool(os.environ.get("RENDER")),
        "depot": os.environ.get("RENDER_GIT_REPO_SLUG", ""),
        "version": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
    })


def _fichier(contenu, type_mime, nom):
    reponse = HttpResponse(contenu, content_type=type_mime)
    reponse["Content-Disposition"] = f'attachment; filename="{parametres.FICHIER}_{nom}"'
    reponse["Cache-Control"] = "no-store"
    return reponse


@reserve_admin
def sauvegarde(request):
    return _fichier(json.dumps(services.exporter(), ensure_ascii=False, indent=1), "application/json",
                    f"{timezone.localdate()}.json")


@reserve_admin
def export_excel(request, type):
    def cellule(valeur):
        valeur = services.lisible(valeur)
        # Excel exécuterait un texte qui commence par ces caractères comme une formule.
        return "'" + valeur if valeur[:1] in ("=", "+", "-", "@", "\t", "\r") else valeur

    reponse = _fichier("\ufeff", "text/csv; charset=utf-8", f"{type.code}s_{timezone.localdate()}.csv")
    sortie = csv.writer(reponse, delimiter=";")
    sortie.writerow(["Tournée n°", "Date", "Responsable du suivi", *(type.libelle(c) for c in type.champs)])
    for ligne in type.modele.objects.select_related("tournee").order_by("tournee__date_tournee", "pk"):
        t = ligne.tournee
        sortie.writerow([t.pk, cellule(t.date_tournee), cellule(t.responsable),
                         *(cellule(getattr(ligne, c.nom)) for c in type.champs)])
    return reponse


@login_required
def importer(request):
    """Reprise des données de l'ancienne version PHP, ou d'une sauvegarde (administrateur seulement)."""
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "POST":
        fichier = request.FILES.get("fichier")
        try:
            if fichier is None:
                raise ValidationError("Choisissez un fichier.")
            nombre = services.importer(json.loads(fichier.read().decode("utf-8-sig")))
        except ValueError:
            messages.error(request, "Ce fichier n'est pas un fichier JSON valide.")
        except ValidationError as erreur:
            messages.error(request, " ".join(erreur.messages))
        else:
            messages.success(request, f"{nombre} tournées importées.")
            return redirect("liste")
    return render(request, "registre/importer.html")
