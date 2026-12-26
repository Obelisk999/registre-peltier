from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, register_converter

from registre import tablettes, views
from registre.acces import FormulaireConnexion
from registre.fiches import FICHES


class TypeDeFiche:
    regex = "|".join(FICHES)

    def to_python(self, valeur):
        return FICHES[valeur]

    def to_url(self, valeur):
        return getattr(valeur, "code", valeur)


register_converter(TypeDeFiche, "fiche")

urlpatterns = [
    path("", views.accueil, name="accueil"),
    # Tablettes
    path("saisie/", views.saisie, name="saisie"),
    path("saisie/commencer/", views.commencer, name="commencer"),
    path("saisie/enregistrer/", views.enregistrer, name="enregistrer"),
    path("saisie/tournee/<int:id>/", views.saisie_tournee, name="saisie_tournee"),
    path("saisie/tournee/<int:id>/terminer/", views.terminer, name="terminer"),
    path("saisie/tournee/<int:id>/<fiche:type>/", views.nouvelle_fiche, name="nouvelle_fiche"),
    path("saisie/<fiche:type>/<int:id>/", views.fiche, name="fiche"),
    # Bureau de l'administratrice
    path("jour/", views.jour, name="aller_au_jour"),
    path("jour/<str:date>/", views.jour, name="jour"),
    path("tournees/", views.liste, name="liste"),
    path("tournees/<int:id>/", views.tournee, name="tournee"),
    path("tournees/<int:id>/supprimer/", views.supprimer, name="supprimer"),
    path("lignes/<fiche:type>/<int:id>/supprimer/", views.supprimer_ligne, name="supprimer_ligne"),
    path("donnees/", views.donnees, name="donnees"),
    path("donnees/sauvegarde.json", views.sauvegarde, name="sauvegarde"),
    path("donnees/<fiche:type>.csv", views.export_excel, name="export_excel"),
    path("importer/", views.importer, name="importer"),
    # Accès
    path("tablettes/", tablettes.tablettes, name="tablettes"),
    path("tablettes/<int:id>/qr/", tablettes.qr_tablette, name="qr_tablette"),
    path("tablettes/<int:id>/relier/", tablettes.relier_tablette, name="relier_tablette"),
    path("tablettes/<int:id>/retirer/", tablettes.retirer_tablette, name="retirer_tablette"),
    path("activer/<int:id>/<str:jeton>/", tablettes.activer_tablette, name="activer_tablette"),
    path("connexion/", auth_views.LoginView.as_view(authentication_form=FormulaireConnexion), name="connexion"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="deconnexion"),
    path("admin/", admin.site.urls),
]
