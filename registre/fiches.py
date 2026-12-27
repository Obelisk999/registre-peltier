"""Les 3 tableaux du registre. Les champs qui ont une « question » sont posés aux agents ; le bureau les voit tous."""
from dataclasses import dataclass

from .models import Chargement, Evacuation, Transport
from .parametres import DESTINATION

OUI_NON = ("Oui", "Non")


@dataclass(frozen=True)
class Champ:
    nom: str
    type: str = "texte"  # texte, suggestions, cases, choix, heure, moment ou long
    options: tuple = ()
    requis: bool = False
    clavier: str = "text"
    question: str = ""  # la question du formulaire des agents ; vide = champ réservé au bureau


@dataclass(frozen=True)
class Fiche:
    code: str
    modele: type
    titre: str
    tableau: str
    champs: tuple
    agent: str = ""  # le champ rempli par « Votre nom »
    date: str = ""  # le champ rempli tout seul avec la date et l'heure de l'envoi

    def libelle(self, champ):
        texte = str(self.modele._meta.get_field(champ.nom).verbose_name)
        return texte[:1].upper() + texte[1:]

    @property
    def questions(self):
        return [champ for champ in self.champs if champ.question]


FICHES = {f.code: f for f in (
    Fiche("evacuation", Evacuation, "Évacuation",
          "1. Évacuation intérieure des déchets ordinaires vers le point de collecte extérieur", (
              Champ("service_zone", "service", requis=True, question="Quel service ?"),
              Champ("nb_sacs", requis=True, clavier="numeric", question="Combien de sacs ?"),
              Champ("num_bon_sortie"),
              Champ("verif_epi", "cases", ("Masque", "Gants", "Chariot"), question="Vous avez"),
              Champ("moyen_deplacement", "suggestions", ("Chariot",)),
              Champ("depot_point_regroupement", "suggestions", OUI_NON),
              Champ("signature_agent", "suggestions", requis=True),
              Champ("observations", "long"),
          ), agent="signature_agent"),
    Fiche("chargement", Chargement, "Chargement du véhicule",
          "2. Collecte et chargement des déchets dans le véhicule de transport", (
              Champ("date_heure", "moment", requis=True),
              Champ("nb_bacs", requis=True, clavier="numeric", question="Combien de bacs ?"),
              Champ("nom_agent", "suggestions", requis=True),
              Champ("verif_epi", "cases", ("Masque", "Gants"), question="Vous avez"),
              Champ("visa_equipe", "suggestions"),
              Champ("etat_bacs", "suggestions"),
              Champ("heure_depart", "heure"),
              Champ("signature_agent"),
              Champ("observations", "long"),
          ), agent="nom_agent", date="date_heure"),
    Fiche("transport", Transport, "Transport vers Peltier",
          "3. Transport et acheminement des déchets vers Peltier", (
              Champ("nom_chauffeur", "suggestions", requis=True),
              Champ("date_depart", "moment", requis=True),
              Champ("num_bon_sortie", question="Numéro du bon de sortie"),
              Champ("recuperation", "suggestions", OUI_NON),
              Champ("sorti_dechets", "suggestions", OUI_NON),
              Champ("signature_chauffeur"),
              Champ("date_arrivee", "moment"),
              Champ("visa_peltier"),
              Champ("depot_verifie", "choix", OUI_NON),
              Champ("observations", "long"),
          ), agent="nom_chauffeur", date="date_depart"),
)}

# Ce que l'agent peut faire, dans l'ordre du travail.
ETAPES = {
    "evacuation": "Je ramasse les sacs",
    "chargement": "Je charge le camion",
    "transport": f"Je pars à {DESTINATION}",
    "arrivee": f"Je suis arrivé à {DESTINATION}",
}
# Demandé à l'arrivée, sur la ligne du transport déjà enregistrée.
ARRIVEE = Champ("depot_verifie", "choix", OUI_NON, question="Dépôt vérifié ?")

# Colonnes de l'ancienne base -> nom actuel
ANCIENS_NOMS = {
    "observation": "observations",
    # Base qui n'a pas reçu mise_a_jour_base.sql
    "col3": "nb_sacs", "col4": "num_bon_sortie", "col5": "moyen_deplacement",
    "col6": "depot_point_regroupement", "col7": "signature_agent", "col8": "observations",
}
