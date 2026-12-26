"""Les 3 tableaux du registre : champs demandés, dans l'ordre de l'écran."""
from dataclasses import dataclass

from .models import Chargement, Evacuation, Transport

OUI_NON = ("Oui", "Non")


@dataclass(frozen=True)
class Champ:
    nom: str
    type: str = "texte"  # texte, suggestions, cases, choix, heure, moment ou long
    options: tuple = ()
    requis: bool = False
    clavier: str = "text"
    aide: str = ""


@dataclass(frozen=True)
class Fiche:
    code: str
    modele: type
    titre: str
    tableau: str
    champs: tuple

    def libelle(self, champ):
        texte = str(self.modele._meta.get_field(champ.nom).verbose_name)
        return texte[:1].upper() + texte[1:]


FICHES = {f.code: f for f in (
    Fiche("evacuation", Evacuation, "Évacuation",
          "1. Évacuation intérieure des déchets ordinaires vers le point de collecte extérieur", (
              Champ("service_zone", requis=True),
              Champ("nb_sacs", requis=True, clavier="numeric"),
              Champ("num_bon_sortie"),
              Champ("verif_epi", "cases", ("Masque", "Gants", "Chariot")),
              Champ("moyen_deplacement", "suggestions", ("Chariot",)),
              Champ("depot_point_regroupement", "suggestions", OUI_NON),
              Champ("signature_agent", "suggestions", requis=True, aide="Votre nom"),
              Champ("observations", "long"),
          )),
    Fiche("chargement", Chargement, "Chargement du véhicule",
          "2. Collecte et chargement des déchets dans le véhicule de transport", (
              Champ("date_heure", "moment", requis=True),
              Champ("nb_bacs", requis=True, clavier="numeric"),
              Champ("nom_agent", "suggestions", requis=True),
              Champ("verif_epi", "cases", ("Masque", "Gants")),
              Champ("visa_equipe", "suggestions"),
              Champ("etat_bacs", "suggestions"),
              Champ("heure_depart", "heure"),
              Champ("signature_agent", aide="Votre nom"),
              Champ("observations", "long"),
          )),
    Fiche("transport", Transport, "Transport vers Peltier",
          "3. Transport et acheminement des déchets vers Peltier", (
              Champ("nom_chauffeur", "suggestions", requis=True),
              Champ("date_depart", "moment", requis=True),
              Champ("num_bon_sortie", aide="À présenter à la sécurité"),
              Champ("recuperation", "suggestions", OUI_NON),
              Champ("sorti_dechets", "suggestions", OUI_NON),
              Champ("signature_chauffeur", aide="Votre nom"),
              Champ("date_arrivee", "moment", aide="À remplir une fois sur place"),
              Champ("visa_peltier"),
              Champ("depot_verifie", "choix", OUI_NON),
              Champ("observations", "long"),
          )),
)}

# Colonnes de l'ancienne base -> nom actuel
ANCIENS_NOMS = {
    "observation": "observations",
    # Base qui n'a pas reçu mise_a_jour_base.sql
    "col3": "nb_sacs", "col4": "num_bon_sortie", "col5": "moyen_deplacement",
    "col6": "depot_point_regroupement", "col7": "signature_agent", "col8": "observations",
}
