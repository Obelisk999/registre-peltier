import datetime
import json
import os
import threading
import uuid
from unittest import mock, skipUnless

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from . import parametres, services
from .fiches import FICHES
from .models import Chargement, Evacuation, Tournee, Transport

JOUR = datetime.date(2026, 12, 21)


def heure(jour, heures, minutes=0):
    return timezone.make_aware(datetime.datetime(2026, 12, jour, heures, minutes))


class RegistreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("chef", password="x")
        cls.agent = User.objects.create_user("agent", password="x")

    def setUp(self):
        self.client.force_login(self.agent)
        horloge = mock.patch("registre.services.aujourdhui", return_value=JOUR)
        horloge.start()
        self.addCleanup(horloge.stop)
        self.tournee = services.commencer_tournee()

    def envoyer(self, type="evacuation", **champs):
        base = {
            "evacuation": {"service_zone": "Laboratoire", "nb_sacs": "3", "verif_epi": ["Masque", "Gants"],
                           "signature_agent": "Awa"},
            "chargement": {"date_heure": "2026-12-21T09:04", "nb_bacs": "2", "nom_agent": "Omar", "verif_epi": []},
            "transport": {"nom_chauffeur": "Ali", "date_depart": "2026-12-21T10:00", "verif_epi": []},
        }[type]
        donnees = {"type": type, "id": "0", "tournee": str(self.tournee.pk), "jeton": str(uuid.uuid4())}
        return self.client.post(reverse("enregistrer"), json.dumps(donnees | base | champs),
                                content_type="application/json")

    def test_erreur_interne_cachee(self):
        with mock.patch("registre.services._convertir", side_effect=RuntimeError("SQL secret")):
            with self.assertLogs("registre.views", "ERROR"):
                rep = self.envoyer()
        self.assertEqual(rep.status_code, 500)
        self.assertNotIn("SQL secret", rep.json()["message"])

    def pages_du_bureau(self):
        return [("jour", ["2026-12-21"]), ("liste", []), ("tournee", [self.tournee.pk]), ("reglages", []), ("donnees", []),
                ("sauvegarde", []), ("export_excel", ["evacuation"]), ("importer", [])]

    def test_connexion_obligatoire(self):
        ligne = self.envoyer().json()["id"]
        t = self.tournee.pk
        anonyme = Client()
        for nom, args in [("accueil", []), ("saisie", []), ("nouvelle_fiche", [t, "transport"]),
                          ("fiche", ["evacuation", ligne]), *self.pages_du_bureau()]:
            with self.subTest(nom):
                url = reverse(nom, args=args)
                self.assertRedirects(anonyme.get(url), f"{reverse('connexion')}?next={url}")
        for nom, args in [("supprimer", [t]),
                          ("supprimer_ligne", ["evacuation", ligne]), ("enregistrer", [])]:
            with self.subTest(nom):
                self.assertEqual(anonyme.post(reverse(nom, args=args)).status_code, 302)
        self.tournee.refresh_from_db()
        self.assertIsNone(self.tournee.heure_fin)
        self.assertEqual((Tournee.objects.count(), Evacuation.objects.count()), (1, 1))

    def test_bureau_reserve_a_admin(self):
        ligne = self.envoyer().json()["id"]
        for nom, args in [("nouvelle_fiche", [self.tournee.pk, "transport"]), *self.pages_du_bureau()]:
            with self.subTest(nom):
                self.assertEqual(self.client.get(reverse(nom, args=args)).status_code, 403)
        for nom, args in [("tournee", [self.tournee.pk]), ("supprimer", [self.tournee.pk]),
                          ("supprimer_ligne", ["evacuation", ligne])]:
            with self.subTest(nom):
                self.assertEqual(self.client.post(reverse(nom, args=args)).status_code, 403)
        self.assertEqual(Evacuation.objects.count(), 1)

    def test_accueil_selon_le_compte(self):
        self.assertTemplateUsed(self.client.get(reverse("accueil")), "registre/saisie.html")
        self.client.force_login(self.admin)
        self.assertTemplateUsed(self.client.get(reverse("accueil")), "registre/jour.html")

    def test_csrf_exige(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.agent)
        self.assertEqual(client.post(reverse("enregistrer"), "{}", content_type="application/json").status_code, 403)

    def etape(self, etape, quand=None, **champs):
        """Le formulaire des agents : ni date, ni heure, ni tournée."""
        base = {"evacuation": {"nom": "Awa", "service_zone": "Laboratoire", "nb_sacs": "3", "verif_epi": ["Masque"]},
                "chargement": {"nom": "Omar", "nb_bacs": "2", "verif_epi": []},
                "transport": {"nom": "Ali"}, "arrivee": {}}.get(etape, {})
        donnees = {"etape": etape, "jeton": str(uuid.uuid4()), "observations": ""} | base | champs
        with mock.patch("django.utils.timezone.now", return_value=quand or heure(21, 9)):
            return self.client.post(reverse("enregistrer"), json.dumps(donnees), content_type="application/json")

    def test_formulaire_du_debut_a_la_fin(self):
        """L'agent ne s'occupe pas des tournées : elles s'ouvrent et se ferment toutes seules."""
        Tournee.objects.filter(pk=self.tournee.pk).update(agent1="Awa", agent2="Omar", heure_fin="06:00")
        page = self.client.get(reverse("saisie"))
        self.assertNotContains(page, 'value="arrivee"')  # aucun camion en route
        rep = self.etape("evacuation", heure(21, 8))
        self.assertEqual((rep.status_code, rep.json()["retour"]), (200, reverse("saisie")))
        self.etape("chargement", heure(21, 9))
        self.etape("transport", heure(21, 10))
        t = Tournee.objects.exclude(pk=self.tournee.pk).get()
        self.assertEqual((t.agent1, t.agent2, t.mois_annee, str(t.heure_debut), t.heure_fin),
                         ("Awa", "Omar", "2026-12", "08:00:00", None))
        self.assertEqual((t.evacuations.get().signature_agent, t.chargements.get().nom_agent), ("Awa", "Omar"))
        self.assertEqual(services.lisible(t.chargements.get().date_heure), "21/12/2026 09:00")
        camion = t.transports.get()
        page = self.client.get(reverse("saisie"))
        self.assertContains(page, "Laboratoire, 3 sacs")
        self.assertContains(page, "Camion chargé, 2 bacs")
        self.assertContains(page, "Ali, parti à 10:00")
        self.assertEqual(self.etape("arrivee", heure(21, 10, 45), transport=str(camion.pk)).status_code, 200)
        t.refresh_from_db()
        self.assertEqual((str(t.heure_fin), t.transports.count()), ("10:45:00", 1))
        self.assertNotContains(self.client.get(reverse("saisie")), 'value="arrivee"')
        self.etape("evacuation", heure(21, 14))
        self.assertEqual(Tournee.objects.count(), 3)  # le ramassage suivant ouvre une nouvelle tournée

    def test_arrivee(self):
        camions = [Transport.objects.get(pk=self.etape("transport", nom=nom, observations="Pluie").json()["id"])
                   for nom in ("Ali", "Said")]
        self.assertContains(self.client.get(reverse("saisie")), "Quel camion ?")
        for numero in ("", "x", "999"):
            self.assertEqual(self.etape("arrivee", transport=numero).status_code, 400)
        self.etape("arrivee", heure(21, 11), transport=str(camions[0].pk), observations="Pneu crevé")
        self.etape("arrivee", heure(21, 12), transport=str(camions[0].pk))  # deuxième envoi : rien ne change
        camions[0].refresh_from_db()
        self.assertEqual((services.lisible(camions[0].date_arrivee), camions[0].observations),
                         ("21/12/2026 11:00", "Pluie / Pneu crevé"))
        self.tournee.refresh_from_db()
        self.assertIsNone(self.tournee.heure_fin)  # l'autre camion est encore en route
        ancien = Tournee.objects.create(date_tournee=datetime.date(2026, 12, 19)).transports.create(nom_chauffeur="Vieux")
        self.assertEqual(self.etape("arrivee", transport=str(ancien.pk)).status_code, 400)

    def test_formulaire_incomplet(self):
        """Rien n'est créé, pas même une tournée vide."""
        self.tournee.delete()
        for etape, champs, attendu in [
            ("", {}, "Que faites-vous ?"), ("pause", {}, "Que faites-vous ?"), ("evacuation", {"nom": " "}, "Votre nom"),
            ("evacuation", {"service_zone": ""}, "Quel service ?"), ("evacuation", {"nb_sacs": ""}, "Combien de sacs ?"),
            ("chargement", {"nb_bacs": ""}, "Combien de bacs ?"), ("transport", {"jeton": "x"}, "invalides"),
        ]:
            with self.subTest(etape=etape, champs=champs):
                rep = self.etape(etape, **champs)
                self.assertEqual(rep.status_code, 400)
                self.assertIn(attendu, rep.json()["message"])
        self.assertEqual(Tournee.objects.count(), 0)

    def test_formulaire_envoye_deux_fois(self):
        """Wi-Fi coupé : le nouvel essai garde la première heure et les dernières réponses."""
        jeton = str(uuid.uuid4())
        self.etape("chargement", heure(21, 9), jeton=jeton)
        Tournee.objects.update(heure_fin="09:01")
        self.assertEqual(self.etape("chargement", heure(21, 9, 5), jeton=jeton, nb_bacs="4").status_code, 200)
        ligne = Chargement.objects.get()
        self.assertEqual((ligne.nb_bacs, services.lisible(ligne.date_heure)), ("4", "21/12/2026 09:00"))
        self.assertEqual(Tournee.objects.count(), 1)

    def test_correction_par_un_agent(self):
        """Il revoit les mêmes questions ; ce que le bureau a ajouté n'est pas effacé."""
        ligne = self.envoyer(moyen_deplacement="Brouette").json()["id"]
        page = self.client.get(reverse("fiche", args=["evacuation", ligne]))
        self.assertContains(page, "Combien de sacs ?")
        self.assertNotContains(page, "moyen_deplacement")
        self.client.post(reverse("enregistrer"), json.dumps({"type": "evacuation", "id": str(ligne), "nb_sacs": "5"}),
                         content_type="application/json")
        ligne = Evacuation.objects.get()
        self.assertEqual((ligne.nb_sacs, ligne.moyen_deplacement, ligne.signature_agent), ("5", "Brouette", "Awa"))

    def test_tournee_de_la_nuit(self):
        demain = JOUR + datetime.timedelta(days=1)
        Tournee.objects.update(created_at=heure(21, 23))
        with mock.patch("registre.services.aujourdhui", return_value=demain):
            with mock.patch("django.utils.timezone.now", return_value=heure(22, 1)):
                self.assertEqual(services.tournee_ouverte(), self.tournee)
            with mock.patch("django.utils.timezone.now", return_value=heure(22, 7)):  # oubliée la veille
                self.assertIsNone(services.tournee_ouverte())
        with mock.patch("registre.services.aujourdhui", return_value=JOUR + datetime.timedelta(days=2)):
            self.assertIsNone(services.tournee_ouverte())

    def test_trois_tableaux(self):
        self.envoyer()
        self.envoyer("chargement")
        transport = self.envoyer("transport").json()["id"]
        self.assertEqual(Evacuation.objects.get().verif_epi, "Masque | Gants")
        self.assertEqual(services.bilan([self.tournee])["en_route"], 1)
        self.envoyer("transport", id=transport, date_arrivee="2026-12-21T10:45")
        self.assertEqual(Transport.objects.count(), 1)
        self.assertEqual(services.bilan([self.tournee]),
                         {"tournees": 1, "en_cours": 1, "sacs": 3, "bacs": 2, "transports": 1, "en_route": 0})

    def test_double_envoi(self):
        jeton = str(uuid.uuid4())
        self.assertEqual(self.envoyer(jeton=jeton).json()["id"], self.envoyer(jeton=jeton).json()["id"])
        self.envoyer()  # vrai deuxième passage, avec les mêmes valeurs
        self.assertEqual(Evacuation.objects.count(), 2)

    def test_modification(self):
        ligne = self.envoyer(verif_epi=["Masque", "Lunettes"], moyen_deplacement="Brouette").json()["id"]
        self.client.force_login(self.admin)
        page = self.client.get(reverse("fiche", args=["evacuation", ligne]))
        self.assertContains(page, 'value="Lunettes" checked data-liste')
        self.assertContains(page, 'value="Brouette"')
        self.assertContains(page, "Moyen de déplacement")
        self.envoyer(id=ligne, signature_agent="Hodan", tournee="999")
        ligne = Evacuation.objects.get()
        self.assertEqual((ligne.signature_agent, ligne.tournee), ("Hodan", self.tournee))

    def test_tournees_ouvertes_aux_agents(self):
        ancienne = Tournee.objects.create(date_tournee=datetime.date(2026, 12, 19))
        ligne = ancienne.evacuations.create(service_zone="Laboratoire")
        sans_date = Tournee.objects.create()
        for t in (ancienne, sans_date):
            self.assertEqual(self.envoyer(tournee=t.pk).status_code, 403)
        self.assertEqual(self.client.get(reverse("fiche", args=["evacuation", ligne.pk])).status_code, 403)
        self.assertEqual(self.envoyer(id=ligne.pk).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.envoyer(id=ligne.pk).status_code, 200)

    def test_donnees_invalides(self):
        for corps in ("[", "[]", "{}", '{"type": []}'):
            with self.subTest(corps):
                rep = self.client.post(reverse("enregistrer"), corps, content_type="application/json")
                self.assertEqual(rep.status_code, 400)
        for type, champs in [
            ("evacuation", {"service_zone": " "}), ("evacuation", {"nb_sacs": ""}), ("evacuation", {"signature_agent": ""}),
            ("evacuation", {"service_zone": "x" * 101}), ("evacuation", {"verif_epi": "Masque"}),
            ("evacuation", {"verif_epi": [1]}), ("evacuation", {"nb_sacs": ["3"]}), ("evacuation", {"jeton": "x"}),
            ("chargement", {"date_heure": "2026-13-45T09:00"}), ("chargement", {"heure_depart": "25:00"}),
            ("transport", {"nom_chauffeur": ""}), ("transport", {"date_depart": "demain"}), ("transport", {"depot_verifie": "Peut-être"}),
        ]:
            with self.subTest(champs):
                self.assertEqual(self.envoyer(type, **champs).status_code, 400)
        self.assertEqual(self.envoyer(id="999").status_code, 404)
        self.assertEqual(self.envoyer(tournee="999").status_code, 404)
        self.assertEqual(Evacuation.objects.count() + Chargement.objects.count() + Transport.objects.count(), 0)

    def test_texte_echappe(self):
        ligne = self.envoyer(observations='"><script>alert(1)</script>').json()["id"]
        self.client.force_login(self.admin)
        for url in (reverse("fiche", args=["evacuation", ligne]), reverse("jour", args=["2026-12-21"]),
                    reverse("tournee", args=[self.tournee.pk]), reverse("liste") + "?q=script"):
            page = self.client.get(url)
            self.assertContains(page, "&lt;script&gt;")
            self.assertNotContains(page, "<script>alert(1)")

    def test_tous_les_services_sont_dans_la_liste(self):
        page = self.client.get(reverse("saisie"))
        for services_ in parametres.SERVICES.values():
            for service in services_:
                self.assertContains(page, f"<option>{service}</option>")

    def test_ajout_par_le_bureau(self):
        self.client.force_login(self.admin)
        for fiche in FICHES.values():
            page = self.client.get(reverse("nouvelle_fiche", args=[self.tournee.pk, fiche.code]))
            for champ in fiche.champs:
                self.assertContains(page, f'name="{champ.nom}"')
        self.assertEqual(self.envoyer("transport").json()["retour"], reverse("tournee", args=[self.tournee.pk]))

    def test_suppression(self):
        ligne = self.envoyer().json()["id"]
        self.envoyer("chargement")
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse("supprimer_ligne", args=["evacuation", ligne])),
                             reverse("tournee", args=[self.tournee.pk]))
        self.assertEqual((Evacuation.objects.count(), Chargement.objects.count()), (0, 1))
        self.assertRedirects(self.client.post(reverse("supprimer", args=[self.tournee.pk])), reverse("liste"))
        self.assertEqual((Tournee.objects.count(), Chargement.objects.count()), (0, 0))

    def test_pages_du_bureau(self):
        self.envoyer(observations="Sac percé")
        Tournee.objects.create()  # tournée importée sans date
        self.client.force_login(self.admin)
        page = self.client.get(reverse("jour", args=["2026-12-21"]))
        self.assertContains(page, "Sac percé")
        self.assertNotContains(page, "Moyen de déplacement")  # colonne vide : cachée
        self.client.post(reverse("tournee", args=[self.tournee.pk]),
                         {"date_tournee": "2026-12-20", "heure_debut": "08:00", "responsable": "Hodan"})
        self.tournee.refresh_from_db()
        self.assertEqual((self.tournee.responsable, str(self.tournee.date_tournee)), ("Hodan", "2026-12-20"))
        page = self.client.post(reverse("tournee", args=[self.tournee.pk]), {"date_tournee": "hier"}, follow=True)
        self.assertContains(page, "valeur invalide")
        self.assertContains(self.client.get(reverse("liste")), "Sans date")
        self.assertContains(self.client.get(reverse("liste"), {"q": "percé"}), "Laboratoire")
        self.assertRedirects(self.client.get(reverse("aller_au_jour"), {"date": "2026-12-05"}),
                             reverse("jour", args=["2026-12-05"]))
        for date in ("0001-01-01", "9999-12-31"):
            self.assertEqual(self.client.get(reverse("jour", args=[date])).status_code, 200)
        self.assertEqual(self.client.get(reverse("jour", args=["hier"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("admin:registre_tournee_change", args=[self.tournee.pk])).status_code, 200)

    def test_donnees_sans_secret(self):
        self.client.force_login(self.admin)
        reglages = services.connection.settings_dict
        with mock.patch.dict(reglages, {"HOST": "ep-x.eu-central-1.aws.neon.tech", "USER": "proprio", "PASSWORD": "s3cret"}):
            page = self.client.get(reverse("donnees"))
        self.assertContains(page, "Francfort")
        for secret in ("ep-x", "proprio", "s3cret"):
            self.assertNotContains(page, secret)

    def test_export_excel(self):
        self.envoyer(observations="=1+1")
        self.envoyer("transport")
        self.client.force_login(self.admin)
        texte = self.client.get(reverse("export_excel", args=["evacuation"])).content.decode("utf-8-sig")
        self.assertIn("21/12/2026;;Laboratoire;3;", texte)
        self.assertIn(";'=1+1", texte)
        texte = self.client.get(reverse("export_excel", args=["transport"])).content.decode("utf-8-sig")
        self.assertIn("Ali;21/12/2026 10:00;", texte)

    def test_sauvegarde_puis_restauration(self):
        self.envoyer()
        self.envoyer("chargement", heure_depart="09:30")
        self.envoyer("transport", date_arrivee="2026-12-21T10:45")
        self.client.force_login(self.admin)
        copie = json.loads(self.client.get(reverse("sauvegarde")).content)
        Tournee.objects.all().delete()
        self.assertRedirects(self.importer(copie), reverse("liste"))
        self.assertEqual(services.exporter(), copie)

    def importer(self, donnees):
        fichier = SimpleUploadedFile("export.json", json.dumps(donnees).encode())
        return self.client.post(reverse("importer"), {"fichier": fichier})

    def ancien_export(self, **champs):
        """Comme outils/exporter_mysql.php : toutes les colonnes, NULL compris."""
        ligne = {"id": 1, "tournee_id": 7}
        evacuation = ligne | {"service_zone": "Cantine", "nb_sacs": "4", "verif_epi": None}
        evacuation["observation"] = "note"
        tournee = {
            "id": 7, "hopital": "AL SHIFA", "mois_annee": "2026-12", "date_tournee": "2026-12-05",
            "heure_debut": "08:00:00", "heure_fin": None, "agent1": "Ali", "agent2": None, "responsable": None,
            "signature_resp": None, "date_resp": None, "created_at": "2026-12-05 09:04:00",
            "evacuations": [evacuation],
            "chargements": [ligne | {"date_heure": "2026-12-05 09:04:00", "heure_depart": "09:30:00", "nb_bacs": "2"}],
            "transports": [ligne | {"date_depart": "2026-12-05 10:00:00", "date_arrivee": None, "depot_verifie": "oui"}],
        }
        return {"registre": parametres.FICHIER, "tournees": [tournee | champs]}

    def test_import(self):
        Tournee.objects.all().delete()
        self.assertEqual(self.importer(self.ancien_export()).status_code, 403)  # réservé à l'administrateur
        self.client.force_login(self.admin)
        self.assertRedirects(self.importer(self.ancien_export()), reverse("liste"))
        t = Tournee.objects.get()
        self.assertEqual((t.pk, t.agent2, t.evacuations.get().nb_sacs), (7, "", "4"))
        self.assertEqual(services.lisible(t.chargements.get().date_heure), "05/12/2026 09:04")
        self.assertEqual((t.evacuations.get().observations, t.transports.get().depot_verifie), ("note", "Oui"))
        self.assertEqual(services.commencer_tournee().pk, 8)  # la numérotation continue
        self.importer(self.ancien_export())  # deuxième import refusé
        self.assertEqual(Tournee.objects.count(), 2)

    def test_import_invalide_annule_tout(self):
        Tournee.objects.all().delete()
        self.client.force_login(self.admin)
        bon = self.ancien_export()
        mauvais = self.ancien_export(id=8, heure_debut="99:00")
        self.importer(bon | {"tournees": bon["tournees"] + mauvais["tournees"]})
        self.importer(bon | {"registre": "autre_registre"})
        self.importer({"journaux": []})
        self.assertEqual(Tournee.objects.count(), 0)

    def test_creer_admin(self):
        with mock.patch.dict(os.environ, {"ADMIN_USERNAME": "adp", "ADMIN_PASSWORD": "12345"}):
            self.assertRaises(CommandError, call_command, "creer_admin")
        with mock.patch.dict(os.environ, {"ADMIN_USERNAME": "adp", "ADMIN_PASSWORD": "Balai-Vert-Matin-77"}):
            call_command("creer_admin", stdout=mock.Mock())
            call_command("creer_admin", stdout=mock.Mock())
        self.assertTrue(User.objects.get(username="adp").is_superuser)

    def test_champs_des_fiches(self):
        """Chaque colonne des tableaux est demandée à l'écran."""
        techniques = {"id", "tournee", "jeton", "created_at"}
        for f in FICHES.values():
            self.assertEqual({c.nom for c in f.champs}, {c.name for c in f.modele._meta.fields} - techniques)


class ConcurrenceTests(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "PostgreSQL seulement")
    def test_deux_tablettes_ouvrent_une_seule_tournee(self):
        depart = threading.Barrier(6)

        def ouvrir():
            try:
                depart.wait()
                services.commencer_tournee()
            finally:
                connection.close()

        fils = [threading.Thread(target=ouvrir) for _ in range(6)]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
        self.assertEqual(Tournee.objects.count(), 1)
