import csv
import datetime
import json
import logging
import uuid
from dataclasses import replace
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
from .fiches import ARRIVEE, ETAPES, FICHES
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
    return reverse("tournee", args=[tournee.pk]) if user.is_staff else reverse("saisie")


@login_required
def accueil(request):
    if request.user.is_staff:
        return _page_jour(request, services.aujourdhui())
    return saisie(request)


# ---------- Le formulaire ----------

@login_required
def saisie(request):
    """Une seule page : ce que l'agent fait, son nom, une ou deux questions."""
    camions = list(services.camions_en_route())
    etapes = [{"code": code, "titre": titre, "note": parametres.NOTES.get(code),
               "champs": services.champs_a_afficher(FICHES[code], FICHES[code].questions) if code in FICHES
               else services.champs_a_afficher(FICHES["transport"], [ARRIVEE])}
              for code, titre in ETAPES.items() if code != "arrivee" or camions]
    return render(request, "registre/saisie.html", {
        "jour": services.aujourdhui(), "etapes": etapes, "camions": camions, "noms": services.noms_agents(),
        "jeton": uuid.uuid4(), "faits": services.deja_fait()})


@reserve_admin
def nouvelle_fiche(request, id, type):
    """Le bureau ajoute une ligne oubliée dans une tournée."""
    return _page_fiche(request, type, get_object_or_404(Tournee, pk=id))


@login_required
def fiche(request, type, id):
    ligne = get_object_or_404(type.modele.objects.select_related("tournee"), pk=id)
    _verifier(request.user, ligne.tournee)
    return _page_fiche(request, type, ligne.tournee, ligne)


def _page_fiche(request, type, tournee, ligne=None):
    """Tous les champs pour le bureau, les mêmes questions que d'habitude pour les agents."""
    complet = request.user.is_staff
    agent = next(c for c in type.champs if c.nom == type.agent)
    champs = type.champs
    if not complet:
        remarque = next(c for c in type.champs if c.nom == "observations")
        champs = [replace(agent, question="Votre nom"), *type.questions, replace(remarque, question="Un problème ?")]
        if type.code == "transport" and ligne.date_arrivee:
            champs.insert(-1, ARRIVEE)
    return render(request, "registre/fiche.html", {
        "fiche": type, "tournee": tournee, "ligne": ligne, "complet": complet,
        "champs": services.champs_a_afficher(type, champs, ligne, complet=complet),
        "jeton": uuid.uuid4(), "retour": _retour(request.user, tournee)})


@login_required
@require_POST
def enregistrer(request):
    try:
        donnees = json.loads(request.body)
        if "etape" in donnees:
            return _reponse(request, lambda: services.enregistrer_etape(donnees), reverse("saisie"))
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
    return _reponse(request, lambda: services.enregistrer_ligne(type_fiche, donnees, tournee, ligne),
                    _retour(request.user, tournee))


def _reponse(request, action, retour):
    try:
        resultat = action()
    except ValidationError as erreur:
        return _erreur(" ".join(erreur.messages), 400)
    except Exception:
        # Le détail reste dans les logs du serveur, pas dans le navigateur.
        logger.exception("Échec de l'enregistrement d'une ligne")
        return _erreur("Le serveur n'a pas pu enregistrer. Réessayez.", 500)
    messages.success(request, f"Enregistré : {resultat.resume}")
    return JsonResponse({"ok": True, "id": resultat.pk, "retour": retour})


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
def reglages(request):
    return render(request, "registre/reglages.html")


@reserve_admin
def donnees(request):
    return render(request, "registre/donnees.html", {"stockage": services.stockage(), "fiches": FICHES.values()})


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
