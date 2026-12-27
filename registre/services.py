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
from .fiches import ANCIENS_NOMS, ARRIVEE, FICHES
from .models import Tournee, Transport

SEPARATEUR = " | "
PAUSE_MAX = datetime.timedelta(hours=6)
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
    """La tournée en cours : celle d'aujourd'hui, ou celle d'hier soir si elle continue après minuit."""
    jour = aujourdhui()
    hier = jour - datetime.timedelta(days=1)
    ouverte = Tournee.objects.filter(heure_fin=None, date_tournee__range=(hier, jour)).order_by("-pk").first()
    if ouverte and ouverte.date_tournee == hier:
        # Une tournée oubliée hier ne reçoit pas les sacs d'aujourd'hui.
        activites = [ouverte.created_at, *(ligne.created_at for fiche in FICHES.values()
                                           for ligne in getattr(ouverte, f"{fiche.code}s").all() if ligne.created_at)]
        if timezone.now() - max(activites) > PAUSE_MAX:
            return None
    return ouverte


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
    """Ajoute ou modifie UNE ligne, sans toucher à celles des autres tablettes.

    Le formulaire des agents ne pose pas toutes les questions : ce qui manque garde sa valeur, ou reste vide.
    """
    valeurs = {}
    for champ in fiche.champs:
        if existante and champ.nom not in donnees:
            continue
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
            raise ValidationError(f"Il manque : {champ.question or fiche.libelle(champ)}")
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


# ---------- Formulaire des agents ----------

def camions_en_route():
    """Les départs d'aujourd'hui et d'hier dont l'arrivée n'est pas encore enregistrée."""
    jour = aujourdhui()
    return Transport.objects.filter(
        date_arrivee=None, tournee__date_tournee__range=(jour - datetime.timedelta(days=1), jour)).order_by("-pk")


@transaction.atomic
def enregistrer_etape(donnees):
    """Une réponse du formulaire : la date, l'heure et la tournée sont ajoutées ici, l'agent n'y pense pas."""
    etape = texte(donnees.get("etape"))
    if etape == "arrivee":
        return _enregistrer_arrivee(donnees)
    fiche = FICHES.get(etape)
    if fiche is None:
        raise ValidationError("Il manque : Que faites-vous ?")
    if not texte(donnees.get("nom")):
        raise ValidationError("Il manque : Votre nom")
    valeurs = {champ.nom: donnees[champ.nom] for champ in fiche.questions if champ.nom in donnees}
    valeurs |= {fiche.agent: donnees["nom"], "observations": donnees.get("observations"), "jeton": donnees.get("jeton")}
    if fiche.date:
        valeurs[fiche.date] = timezone.localtime().replace(second=0, microsecond=0).isoformat()
    try:
        deja = fiche.modele.objects.filter(jeton=uuid.UUID(texte(donnees.get("jeton")))).first()
    except ValueError:
        deja = None
    if deja:  # renvoyé après une coupure : on garde la première heure, avec les dernières réponses
        valeurs.pop(fiche.date, None)
        return enregistrer_ligne(fiche, valeurs, deja.tournee, deja)
    return enregistrer_ligne(fiche, valeurs, commencer_tournee())


def _enregistrer_arrivee(donnees):
    """Complète le départ déjà enregistré, puis ferme la tournée quand plus aucun camion n'est en route."""
    numero = texte(donnees.get("transport"))
    transport = Transport.objects.select_related("tournee").filter(pk=numero if numero.isdecimal() else 0).first()
    if transport is None:
        raise ValidationError("Il manque : Quel camion ?")
    if transport.date_arrivee:
        return transport  # déjà enregistrée : un double envoi ne change rien
    if not camions_en_route().filter(pk=transport.pk).exists():
        raise ValidationError("Ce départ est trop ancien. Appelez la responsable.")
    remarques = [transport.observations, texte(donnees.get("observations"))]
    reponse = {ARRIVEE.nom: donnees[ARRIVEE.nom]} if donnees.get(ARRIVEE.nom) else {}
    enregistrer_ligne(FICHES["transport"], reponse | {
        "date_arrivee": timezone.localtime().replace(second=0, microsecond=0).isoformat(),
        "observations": " / ".join(filter(None, remarques)),
    }, transport.tournee, transport)
    if not transport.tournee.transports.filter(date_arrivee=None).exists():
        terminer_tournee(transport.tournee)
    return transport


def noms_agents(limite=60):
    """Derniers noms saisis dans les 3 tableaux, rangés de A à Z pour la liste « Votre nom »."""
    noms = []
    for fiche in FICHES.values():
        noms += fiche.modele.objects.exclude(**{fiche.agent: ""}).order_by("-pk").values_list(fiche.agent, flat=True)[:500]
    return sorted(list(dict.fromkeys(noms))[:limite], key=str.casefold)


def deja_fait(limite=30):
    """Ce qui a été enregistré aujourd'hui, ou depuis hier soir si la tournée continue."""
    jours = {aujourdhui()}
    ouverte = tournee_ouverte()
    if ouverte:
        jours.add(ouverte.date_tournee)
    faits = []
    for fiche in FICHES.values():
        for ligne in fiche.modele.objects.filter(tournee__date_tournee__in=jours).order_by("-pk")[:limite]:
            quand = getattr(ligne, "date_arrivee", None) or (getattr(ligne, fiche.date) if fiche.date else ligne.created_at)
            ordre = max(filter(None, [ligne.created_at or ligne.tournee.created_at, getattr(ligne, "date_arrivee", None)]))
            faits.append({"fiche": fiche, "ligne": ligne, "agent": getattr(ligne, fiche.agent), "heure": quand,
                          "ordre": ordre})
    faits.sort(key=lambda f: f["ordre"], reverse=True)
    return faits[:limite]


def suggestions(fiche, champ, limite=20):
    """Valeurs proposées pendant la saisie : les options prévues puis les dernières saisies."""
    recentes = fiche.modele.objects.exclude(**{champ.nom: ""}).order_by("-pk").values_list(champ.nom, flat=True)
    return list(dict.fromkeys([*champ.options, *recentes[:200]]))[:limite]


def champs_a_afficher(fiche, champs, ligne=None, initial=None, complet=False):
    """Tout ce qu'il faut à la page pour dessiner les questions."""
    resultat = []
    for champ in champs:
        valeur = getattr(ligne, champ.nom) if ligne else (initial or {}).get(champ.nom, "")
        element = {"nom": champ.nom, "type": champ.type, "requis": champ.requis, "clavier": champ.clavier,
                   "libelle": fiche.libelle(champ) if complet else champ.question, "valeur": valeur,
                   "id": f"{fiche.code}-{champ.nom}", "max": fiche.modele._meta.get_field(champ.nom).max_length}
        if champ.type == "cases":
            cochees = valeur.split(SEPARATEUR) if valeur else []
            element["options"] = [(o, o in cochees) for o in dict.fromkeys([*champ.options, *cochees])]
        elif champ.type == "choix":
            element["options"] = [(o, o == valeur) for o in dict.fromkeys([*champ.options, *filter(None, [valeur])])]
        elif champ.type == "service":
            prevus = [s for services in parametres.SERVICES.values() for s in services]
            element["etages"] = parametres.SERVICES.items()
            element["autre"] = valeur if valeur not in prevus else ""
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
    """Les 3 tableaux d'une tournée, sans les colonnes où rien n'est écrit."""
    resultat = []
    for fiche in FICHES.values():
        lignes = list(getattr(tournee, f"{fiche.code}s").all())
        champs = [c for i, c in enumerate(fiche.champs) if i == 0 or any(getattr(ligne, c.nom) for ligne in lignes)]
        resultat.append({
            "fiche": fiche,
            "colonnes": [fiche.libelle(c) for c in champs],
            "lignes": [{"id": ligne.pk, "cellules": [lisible(getattr(ligne, c.nom)) for c in champs]}
                       for ligne in lignes]})
    return resultat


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
