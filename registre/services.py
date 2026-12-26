"""Règles du registre : tournées, enregistrement, tableaux, export et import."""
import datetime
import uuid

from django.core.exceptions import ValidationError
from django.core.management.color import no_style
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time

from . import parametres
from .fiches import ANCIENS_NOMS, FICHES
from .models import Tournee

SEPARATEUR = " | "
CHAMPS_TOURNEE = {
    "hopital": None, "date_tournee": parse_date, "heure_debut": parse_time, "heure_fin": parse_time,
    "agent1": None, "agent2": None, "responsable": None, "signature_resp": None, "date_resp": parse_date,
}


def texte(valeur):
    return "" if valeur is None else str(valeur).replace("\x00", "").strip()


def _analyser(valeur, fonction, libelle):
    """Texte -> date ou heure ; vide -> None ; invalide -> ValidationError."""
    valeur = texte(valeur)
    if not valeur:
        return None
    try:
        resultat = fonction(valeur)
    except ValueError:
        resultat = None
    if resultat is None:
        raise ValidationError(f"{libelle} : valeur invalide ({valeur}).")
    return resultat


def _moment(valeur):
    moment = parse_datetime(valeur)
    return timezone.make_aware(moment) if moment and timezone.is_naive(moment) else moment


ANALYSEURS = {"heure": parse_time, "moment": _moment}


def _convertir(fiche, champ, valeur):
    if champ.type in ANALYSEURS:
        return _analyser(valeur, ANALYSEURS[champ.type], fiche.libelle(champ))
    return texte(valeur)


def _controler(objet, exclure=()):
    """Longueurs maximales, avec le nom du champ dans le message."""
    try:
        objet.clean_fields(exclude=exclure)
    except ValidationError as erreur:
        raise ValidationError([f"{objet._meta.get_field(nom).verbose_name} : {' '.join(textes)}"
                               for nom, textes in erreur.message_dict.items()]) from erreur


# ---------- Tournées ----------

def aujourdhui():
    return timezone.localdate()


def tournee_ouverte():
    """La tournée en cours. Une tournée commencée hier soir et pas terminée en fait partie."""
    jour = aujourdhui()
    return Tournee.objects.filter(
        heure_fin=None, date_tournee__range=(jour - datetime.timedelta(days=1), jour)).order_by("-pk").first()


@transaction.atomic
def commencer_tournee():
    """Ouvre une tournée, ou rend celle qui est déjà en cours."""
    if connection.vendor == "postgresql":
        # Deux tablettes qui commencent en même temps n'ouvrent qu'une seule tournée.
        with connection.cursor() as curseur:
            curseur.execute("SELECT pg_advisory_xact_lock(1)")
    ouverte = tournee_ouverte()
    if ouverte:
        return ouverte
    # Les agents principaux changent rarement : on reprend ceux de la dernière tournée.
    precedente = Tournee.objects.exclude(agent1="", agent2="").order_by("-pk").first() or Tournee()
    return Tournee.objects.create(
        hopital=parametres.HOPITAL, date_tournee=aujourdhui(),
        heure_debut=timezone.localtime().time().replace(second=0, microsecond=0),
        agent1=precedente.agent1, agent2=precedente.agent2)


def terminer_tournee(tournee):
    """Ne change pas une heure de fin déjà enregistrée."""
    fin = timezone.localtime().time().replace(second=0, microsecond=0)
    Tournee.objects.filter(pk=tournee.pk, heure_fin=None).update(heure_fin=fin)


def modifier_tournee(tournee, donnees):
    for nom, fonction in CHAMPS_TOURNEE.items():
        valeur = donnees.get(nom)
        libelle = str(Tournee._meta.get_field(nom).verbose_name).capitalize()
        setattr(tournee, nom, _analyser(valeur, fonction, libelle) if fonction else texte(valeur))
    _controler(tournee)


# ---------- Lignes des 3 tableaux ----------

@transaction.atomic
def enregistrer_ligne(fiche, donnees, tournee, existante=None):
    """Ajoute ou modifie UNE ligne, sans toucher à celles des autres tablettes."""
    valeurs = {}
    for champ in fiche.champs:
        brut = donnees.get(champ.nom)
        avant = getattr(existante, champ.nom) if existante else ""
        if champ.type == "cases":
            brut = brut if brut is not None else []
            if not isinstance(brut, list) or not all(isinstance(v, str) for v in brut):
                raise ValidationError("Données invalides")
            brut = SEPARATEUR.join(filter(None, map(texte, brut)))
        elif isinstance(brut, (list, dict)):
            raise ValidationError("Données invalides")
        valeur = _convertir(fiche, champ, brut)
        if champ.type == "choix" and valeur and valeur not in champ.options and valeur != avant:
            raise ValidationError(f"{fiche.libelle(champ)} : choix invalide.")
        if champ.requis and valeur in ("", None):
            raise ValidationError(f"À remplir : {fiche.libelle(champ).lower()}.")
        valeurs[champ.nom] = valeur

    if existante:
        for nom, valeur in valeurs.items():
            setattr(existante, nom, valeur)
        _controler(existante, ["tournee"])
        existante.save(update_fields=list(valeurs))
        return existante

    try:
        jeton = uuid.UUID(texte(donnees.get("jeton")))
    except ValueError:
        raise ValidationError("Données invalides") from None
    _controler(fiche.modele(**valeurs), ["tournee"])
    # Même envoi reçu deux fois (réseau coupé puis nouvel essai) : on ne garde qu'une ligne.
    ligne, _ = fiche.modele.objects.get_or_create(
        jeton=jeton, defaults={**valeurs, "tournee": tournee, "created_at": timezone.now()})
    return ligne


def suggestions(fiche, champ, limite=8):
    """Valeurs proposées en un seul appui : les options prévues puis les dernières saisies."""
    recentes = fiche.modele.objects.exclude(**{champ.nom: ""}).order_by("-pk").values_list(champ.nom, flat=True)
    return list(dict.fromkeys([*champ.options, *recentes[:200]]))[:limite]


def champs_a_afficher(fiche, ligne=None, initial=None):
    """Tout ce qu'il faut à la page pour dessiner la fiche."""
    resultat = []
    for champ in fiche.champs:
        valeur = getattr(ligne, champ.nom) if ligne else (initial or {}).get(champ.nom, "")
        element = {"nom": champ.nom, "type": champ.type, "libelle": fiche.libelle(champ), "requis": champ.requis,
                   "clavier": champ.clavier, "aide": champ.aide, "valeur": valeur,
                   "max": fiche.modele._meta.get_field(champ.nom).max_length}
        if champ.type == "cases":
            cochees = valeur.split(SEPARATEUR) if valeur else []
            element["options"] = [(o, o in cochees) for o in dict.fromkeys([*champ.options, *cochees])]
        elif champ.type == "choix":
            element["options"] = [(o, o == valeur) for o in dict.fromkeys([*champ.options, *filter(None, [valeur])])]
        elif champ.type == "suggestions":
            element["options"] = suggestions(fiche, champ)
        resultat.append(element)
    return resultat


def lisible(valeur):
    if isinstance(valeur, datetime.datetime):
        return timezone.localtime(valeur).strftime("%d/%m/%Y %H:%M")
    if isinstance(valeur, datetime.date):
        return valeur.strftime("%d/%m/%Y")
    if isinstance(valeur, datetime.time):
        return valeur.strftime("%H:%M")
    return texte(valeur)


def tableaux(tournee):
    """Les 3 tableaux d'une tournée, comme sur le registre papier."""
    return [{
        "fiche": fiche,
        "colonnes": [fiche.libelle(c) for c in fiche.champs],
        "lignes": [{"id": ligne.pk, "cellules": [lisible(getattr(ligne, c.nom)) for c in fiche.champs]}
                   for ligne in getattr(tournee, f"{fiche.code}s").all()],
    } for fiche in FICHES.values()]


def etages(tournee):
    """Les services par étage, avec leurs évacuations dans cette tournée."""
    par_service = {}
    for ligne in tournee.evacuations.all():
        par_service.setdefault(ligne.service_zone, []).append(ligne)
    prevus = [s for services in parametres.SERVICES.values() for s in services]
    groupes = dict(parametres.SERVICES)
    autres = [s for s in par_service if s not in prevus]
    if autres:
        groupes["Autres services"] = autres
    return {
        "etages": [{"nom": nom, "services": [{"nom": s, "lignes": par_service.get(s, [])} for s in services]}
                   for nom, services in groupes.items()],
        "faits": sum(s in par_service for s in prevus),
        "total": len(prevus),
        "pourcent": round(100 * sum(s in par_service for s in prevus) / len(prevus)) if prevus else 0,
    }


def _nombre(valeur):
    return int(valeur) if valeur.isascii() and valeur.isdigit() else 0


def bilan(tournees):
    """Totaux d'une journée. Les quantités écrites en toutes lettres ne sont pas additionnées."""
    transports = [t for tournee in tournees for t in tournee.transports.all()]
    return {
        "tournees": len(tournees),
        "en_cours": sum(t.heure_fin is None for t in tournees),
        "sacs": sum(_nombre(e.nb_sacs) for t in tournees for e in t.evacuations.all()),
        "bacs": sum(_nombre(c.nb_bacs) for t in tournees for c in t.chargements.all()),
        "transports": len(transports),
        "en_route": sum(t.date_arrivee is None for t in transports),
    }


def chercher(recherche, limite=100):
    resultats = []
    for fiche in FICHES.values():
        condition = Q()
        for champ in fiche.champs:
            if champ.type not in ANALYSEURS:
                condition |= Q(**{f"{champ.nom}__icontains": recherche})
        for ligne in fiche.modele.objects.filter(condition).select_related("tournee").order_by("-pk")[:limite]:
            resultats.append({
                "fiche": fiche, "id": ligne.pk, "tournee": ligne.tournee,
                "resume": " · ".join(filter(None, (lisible(getattr(ligne, c.nom)) for c in fiche.champs)))})
    resultats.sort(key=lambda r: (r["tournee"].date_tournee or datetime.date.min, r["tournee"].pk), reverse=True)
    return resultats[:limite]


# ---------- Sauvegarde et import ----------

def _iso(valeur):
    return valeur.isoformat() if hasattr(valeur, "isoformat") else valeur


def exporter():
    """Sauvegarde complète, au format accepté par importer()."""
    tournees = Tournee.objects.order_by("pk").prefetch_related(*(f"{code}s" for code in FICHES))
    return {"registre": parametres.FICHIER, "tournees": [
        {"id": t.pk, "created_at": _iso(t.created_at), "mois_annee": t.mois_annee,
         **{nom: _iso(getattr(t, nom)) for nom in CHAMPS_TOURNEE},
         **{f"{code}s": [{"created_at": _iso(ligne.created_at),
                          **{c.nom: _iso(getattr(ligne, c.nom)) for c in fiche.champs}}
                         for ligne in getattr(t, f"{code}s").all()]
            for code, fiche in FICHES.items()}}
        for t in tournees]}


def _importer_ligne(fiche, tournee, entree):
    entree = {ANCIENS_NOMS.get(nom, nom): valeur for nom, valeur in entree.items()}
    valeurs = {c.nom: _convertir(fiche, c, entree.get(c.nom)) for c in fiche.champs}
    for champ in fiche.champs:
        if champ.type == "choix":  # l'ancienne base écrivait « oui » ou « non »
            valeurs[champ.nom] = valeurs[champ.nom].capitalize()
    ligne = fiche.modele(tournee=tournee, **valeurs,
                         created_at=_analyser(entree.get("created_at"), _moment, "Date d'enregistrement"))
    _controler(ligne, ["tournee"])
    return ligne


@transaction.atomic
def importer(donnees):
    """Importe l'export de l'ancienne base MySQL, ou une sauvegarde, en gardant les numéros des tournées."""
    if Tournee.objects.exists():
        raise ValidationError("Le registre contient déjà des tournées : import annulé.")
    if not isinstance(donnees, dict) or not isinstance(donnees.get("tournees"), list):
        raise ValidationError("Ce fichier n'est pas un export du registre.")
    if donnees.get("registre") != parametres.FICHIER:
        raise ValidationError(f"Ce fichier ne vient pas du registre {parametres.DESTINATION}.")

    for entree in donnees["tournees"]:
        try:
            tournee = Tournee(pk=int(entree["id"]), mois_annee=texte(entree.get("mois_annee")))
            cree_le = _analyser(entree.get("created_at"), _moment, "Date de création")
            if cree_le:
                tournee.created_at = cree_le
            modifier_tournee(tournee, entree)
            lignes = {fiche: [_importer_ligne(fiche, tournee, ligne) for ligne in entree[f"{fiche.code}s"]]
                      for fiche in FICHES.values()}
        except (KeyError, TypeError, ValueError, AttributeError) as erreur:
            raise ValidationError("Ce fichier n'est pas un export valide du registre.") from erreur
        except ValidationError as erreur:
            raise ValidationError(f"Tournée n° {entree.get('id')} : {' '.join(erreur.messages)}") from erreur
        tournee.save(force_insert=True)
        for fiche, objets in lignes.items():
            fiche.modele.objects.bulk_create(objets)

    # Les numéros ont été imposés : la prochaine création doit continuer après le dernier.
    with connection.cursor() as curseur:
        for sql in connection.ops.sequence_reset_sql(no_style(), [Tournee]):
            curseur.execute(sql)
    return len(donnees["tournees"])


def stockage():
    """Où sont les données. N'expose ni adresse de connexion, ni utilisateur, ni mot de passe."""
    hote = str(connection.settings_dict.get("HOST") or "")
    with connection.cursor() as curseur:
        if connection.vendor == "postgresql":
            curseur.execute("SELECT pg_database_size(current_database())")
        else:
            curseur.execute("SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()")
        taille = curseur.fetchone()[0]
    neon = hote.endswith(".neon.tech")
    datees = Tournee.objects.exclude(date_tournee=None)
    return {
        "neon": neon,
        "base": "Neon" if neon else "PostgreSQL" if hote else "fichier d'essai",
        "lieu": "Francfort, Allemagne" if "eu-central-1" in hote else "" if hote else "Cet ordinateur",
        "taille": taille,
        "tournees": Tournee.objects.count(),
        "lignes": [(fiche.titre, fiche.modele.objects.count()) for fiche in FICHES.values()],
        "premiere": datees.order_by("date_tournee").first(),
        "derniere": datees.order_by("-date_tournee").first(),
    }
