"""Crée le premier administrateur à partir de ADMIN_USERNAME et ADMIN_PASSWORD.

Utile sur l'offre gratuite de Render, qui ne donne pas accès à un terminal.
Un compte qui existe déjà n'est jamais modifié.
"""
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Crée le premier administrateur s'il n'existe pas"

    def handle(self, *args, **options):
        nom = os.environ.get("ADMIN_USERNAME", "").strip()
        mot_de_passe = os.environ.get("ADMIN_PASSWORD", "")
        if not nom or not mot_de_passe:
            self.stdout.write("ADMIN_USERNAME / ADMIN_PASSWORD absents : aucun administrateur créé.")
            return

        User = get_user_model()
        if User.objects.filter(username=nom).exists():
            self.stdout.write("L'administrateur existe déjà.")
            return
        try:
            validate_password(mot_de_passe, User(username=nom))
        except ValidationError as erreur:
            raise CommandError("ADMIN_PASSWORD refusé : " + " ".join(erreur.messages))
        User.objects.create_superuser(username=nom, password=mot_de_passe)
        self.stdout.write("Administrateur créé.")
