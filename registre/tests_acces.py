import datetime
import re
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from . import acces
from .models import EssaiConnexion

MOT_DE_PASSE = "Balai-Vert-Matin-77"


class AccesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("chef", password=MOT_DE_PASSE)

    def setUp(self):
        self.client.force_login(self.admin)

    def lien(self, reponse):
        return re.search(r'value="http://testserver(/[^"]+)"', reponse.content.decode())[1]

    def ajouter(self, nom="Tablette étage 1"):
        reponse = self.client.post(reverse("tablettes"), {"nom": nom}, follow=True)
        return User.objects.get(first_name=nom), self.lien(reponse)

    def activer(self, lien):
        appareil = Client()
        self.assertEqual(appareil.post(lien).status_code, 302)
        return appareil

    def ouvre(self, appareil):
        return appareil.get(reverse("saisie")).status_code == 200

    def test_tablette_sans_mot_de_passe(self):
        tablette, lien = self.ajouter()
        self.assertFalse(tablette.has_usable_password())
        appareil = Client()
        self.assertContains(appareil.get(lien), "Utiliser cette tablette")
        self.assertFalse(self.ouvre(appareil))  # ouvrir le lien ne suffit pas
        self.assertRedirects(appareil.post(lien), reverse("accueil"))
        self.assertTrue(self.ouvre(appareil))
        self.assertNotContains(appareil.get(reverse("accueil")), "Se déconnecter")
        for page in ("liste", "donnees", "tablettes", "sauvegarde"):
            self.assertEqual(appareil.get(reverse(page)).status_code, 403)

    def test_lien_a_usage_unique(self):
        _, lien = self.ajouter()
        self.activer(lien)
        voleur = Client()
        self.assertEqual((voleur.get(lien).status_code, voleur.post(lien).status_code), (410, 410))
        self.assertFalse(self.ouvre(voleur))

    def test_deux_appareils_en_meme_temps(self):
        """Les deux ont passé la vérification du lien : un seul est autorisé."""
        _, lien = self.ajouter()
        self.activer(lien)
        with mock.patch.object(acces.liens, "check_token", return_value=True):
            second = Client()
            self.assertEqual(second.post(lien).status_code, 410)
        self.assertFalse(self.ouvre(second))

    def test_lien_expire(self):
        _, lien = self.ajouter()
        plus_tard = datetime.datetime.now() + datetime.timedelta(minutes=16)
        with mock.patch.object(acces.LienTablette, "_now", return_value=plus_tard):
            self.assertEqual(Client().post(lien).status_code, 410)

    def test_lien_falsifie(self):
        tablette, lien = self.ajouter()
        autre, _ = self.ajouter("Autre")
        jeton = lien.rstrip("/").split("/")[-1]
        for id, code in [(autre.pk, jeton), (self.admin.pk, jeton), (tablette.pk, "abc-def"), (99999, jeton)]:
            self.assertEqual(Client().post(reverse("activer_tablette", args=[id, code])).status_code, 410)

    def test_retirer_bloque_tout_de_suite(self):
        tablette, lien = self.ajouter()
        appareil = self.activer(lien)
        self.client.post(reverse("retirer_tablette", args=[tablette.pk]))
        self.assertFalse(self.ouvre(appareil))

    def test_nouveau_qr_code_deconnecte_l_ancien_appareil(self):
        tablette, lien = self.ajouter()
        ancien = self.activer(lien)
        nouveau_lien = self.lien(self.client.post(reverse("relier_tablette", args=[tablette.pk]), follow=True))
        self.assertFalse(self.ouvre(ancien))
        self.assertEqual(Client().post(lien).status_code, 410)
        self.assertTrue(self.ouvre(self.activer(nouveau_lien)))

    def test_session_longue_et_prolongee(self):
        _, lien = self.ajouter()
        appareil = self.activer(lien)
        appareil.get(reverse("saisie"))
        self.assertGreater(appareil.session.get_expiry_age(), 364 * 86400)
        demain = timezone.localdate() + datetime.timedelta(days=1)
        with mock.patch("registre.acces.timezone.localdate", return_value=demain):
            self.assertIn("sessionid", appareil.get(reverse("saisie")).cookies)
            self.assertNotIn("sessionid", appareil.get(reverse("saisie")).cookies)

    def test_gestion_reservee_a_l_administratrice(self):
        tablette, lien = self.ajouter()
        for client, attendu in ((Client(), 302), (self.activer(lien), 403)):
            self.assertEqual(client.post(reverse("tablettes"), {"nom": "Pirate"}).status_code, attendu)
            self.assertEqual(client.get(reverse("qr_tablette", args=[tablette.pk])).status_code, attendu)
            for vue in ("relier_tablette", "retirer_tablette"):
                self.assertEqual(client.post(reverse(vue, args=[tablette.pk])).status_code, attendu)
        self.assertEqual(User.objects.count(), 2)

    def test_le_compte_admin_n_est_pas_une_tablette(self):
        for vue in ("relier_tablette", "retirer_tablette"):
            self.assertEqual(self.client.post(reverse(vue, args=[self.admin.pk])).status_code, 404)

    def test_nom_obligatoire_et_unique(self):
        self.ajouter()
        for nom in ("", "   ", "x" * 61, "tablette  ÉTAGE 1".replace("É", "é"), "a\x00b"):
            self.client.post(reverse("tablettes"), {"nom": nom})
        self.assertEqual(User.objects.count(), 2)

    def test_mot_de_passe_reserve_au_bureau(self):
        User.objects.create_user("ancien-agent", password=MOT_DE_PASSE)
        for adresse in (reverse("connexion"), "/admin/login/"):
            client = Client()
            client.post(adresse, {"username": "ancien-agent", "password": MOT_DE_PASSE})
            self.assertFalse(self.ouvre(client))
            client.post(adresse, {"username": "chef", "password": MOT_DE_PASSE})
            self.assertTrue(self.ouvre(client))

    def test_blocage_apres_trop_d_essais(self):
        client = Client()
        adresses = (reverse("connexion"), "/admin/login/")
        for i in range(acces.ESSAIS_PERMIS):
            client.post(adresses[i % 2], {"username": "Chef" if i % 3 else "chef", "password": "faux"})
        self.assertContains(client.post(adresses[0], {"username": "chef", "password": MOT_DE_PASSE}), "Trop d’essais")
        client.post(adresses[1], {"username": "chef", "password": MOT_DE_PASSE})
        self.assertFalse(self.ouvre(client))
        self.assertTrue(self.ouvre(self.client))  # déjà connectée : pas dérangée
        EssaiConnexion.objects.update(quand=timezone.now() - acces.DUREE_BLOCAGE)
        client.post(adresses[0], {"username": "chef", "password": MOT_DE_PASSE})
        self.assertTrue(self.ouvre(client))
