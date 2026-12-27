from django.db import models
from django.utils import timezone


class Tournee(models.Model):
    """Une tournée : la date, les horaires et les responsables. Ses 3 tableaux sont dans les modèles suivants."""

    hopital = models.CharField("hôpital", max_length=100, blank=True)
    mois_annee = models.CharField("mois / année", max_length=7, blank=True, editable=False)
    date_tournee = models.DateField("date de la tournée", null=True, blank=True)
    heure_debut = models.TimeField("heure de début", null=True, blank=True)
    heure_fin = models.TimeField("heure de fin", null=True, blank=True)
    agent1 = models.CharField("agent principal, évacuation", max_length=100, blank=True)
    agent2 = models.CharField("agent principal, chargement", max_length=100, blank=True)
    responsable = models.CharField("responsable du suivi", max_length=100, blank=True)
    signature_resp = models.CharField("signature du responsable", max_length=100, blank=True)
    date_resp = models.DateField("date de signature", null=True, blank=True)
    created_at = models.DateTimeField("créée le", default=timezone.now, editable=False)

    class Meta:
        verbose_name = "tournée"
        verbose_name_plural = "tournées"
        ordering = [models.F("date_tournee").desc(nulls_last=True), "-id"]

    def __str__(self):
        return f"Tournée n° {self.pk} ({self.date_tournee or 'sans date'})"

    def save(self, *args, **kwargs):
        if self.date_tournee:
            self.mois_annee = f"{self.date_tournee:%Y-%m}"
        super().save(*args, **kwargs)


def _quantite(nombre, mot):
    if not nombre.isdecimal():  # quantité écrite en toutes lettres dans l'ancien registre
        return nombre
    return f"{nombre} {mot}{'s' if int(nombre) > 1 else ''}"


class Ligne(models.Model):
    """Une ligne d'un tableau de la tournée."""

    tournee = models.ForeignKey(Tournee, verbose_name="tournée", on_delete=models.CASCADE, related_name="%(class)ss")
    # Identifie l'écran de saisie : le même envoi reçu deux fois ne crée qu'une ligne.
    jeton = models.UUIDField(null=True, unique=True, editable=False)
    created_at = models.DateTimeField("enregistrée le", null=True, editable=False)

    class Meta:
        abstract = True
        ordering = ["id"]


class Evacuation(Ligne):
    """Tableau 1."""

    service_zone = models.CharField("service / zone", max_length=100, blank=True)
    nb_sacs = models.CharField("nombre de sacs", max_length=255, blank=True)
    verif_epi = models.CharField("vérification EPI", max_length=255, blank=True)
    num_bon_sortie = models.CharField("n° du bon de sortie", max_length=255, blank=True)
    moyen_deplacement = models.CharField("moyen de déplacement", max_length=255, blank=True)
    depot_point_regroupement = models.CharField("dépôt au point de regroupement", max_length=255, blank=True)
    signature_agent = models.CharField("signature de l’agent", max_length=255, blank=True)
    observations = models.TextField(blank=True)

    class Meta(Ligne.Meta):
        verbose_name = "évacuation"

    @property
    def resume(self):
        return f"{self.service_zone}, {_quantite(self.nb_sacs, 'sac')}"


class Chargement(Ligne):
    """Tableau 2."""

    date_heure = models.DateTimeField("date et heure", null=True, blank=True)
    nb_bacs = models.CharField("nombre de bacs / quantité", max_length=50, blank=True)
    heure_depart = models.TimeField("heure de départ du véhicule", null=True, blank=True)
    verif_epi = models.CharField("vérification EPI", max_length=255, blank=True)
    nom_agent = models.CharField("nom de l’agent de chargement", max_length=100, blank=True)
    visa_equipe = models.CharField("visa équipe / aide", max_length=100, blank=True)
    etat_bacs = models.CharField("état des bacs après collecte", max_length=255, blank=True)
    signature_agent = models.CharField("signature de l’agent", max_length=100, blank=True)
    observations = models.TextField(blank=True)

    class Meta(Ligne.Meta):
        verbose_name = "chargement"

    @property
    def resume(self):
        return f"Camion chargé, {_quantite(self.nb_bacs, 'bac')}"


class Transport(Ligne):
    """Tableau 3."""

    date_depart = models.DateTimeField("départ", null=True, blank=True)
    date_arrivee = models.DateTimeField("arrivée", null=True, blank=True)
    nom_chauffeur = models.CharField("nom du chauffeur", max_length=100, blank=True)
    recuperation = models.CharField("récupération des déchets", max_length=255, blank=True)
    sorti_dechets = models.CharField("sortie des déchets", max_length=255, blank=True)
    signature_chauffeur = models.CharField("signature du chauffeur", max_length=100, blank=True)
    num_bon_sortie = models.CharField("n° du bon de sortie", max_length=255, blank=True)
    visa_peltier = models.CharField("visa du site de Peltier", max_length=100, blank=True)
    depot_verifie = models.CharField("dépôt vérifié", max_length=10, blank=True)
    observations = models.TextField("observations / incident", blank=True)

    class Meta(Ligne.Meta):
        verbose_name = "transport"

    @property
    def resume(self):
        return "Arrivé à Peltier" if self.date_arrivee else "Parti à Peltier"


class EssaiConnexion(models.Model):
    """Mots de passe ratés, gardés 15 minutes pour bloquer ceux qui cherchent à deviner."""
    nom = models.CharField(max_length=150, db_index=True)
    quand = models.DateTimeField(auto_now_add=True)
