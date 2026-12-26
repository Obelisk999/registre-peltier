from django.contrib import admin

from .fiches import FICHES
from .models import Tournee


@admin.register(Tournee)
class TourneeAdmin(admin.ModelAdmin):
    list_display = ("id", "date_tournee", "heure_debut", "heure_fin", "agent1", "agent2", "responsable")
    list_filter = ("date_tournee",)
    search_fields = ("agent1", "agent2", "responsable")
    inlines = [type(f"{f.modele.__name__}Inline", (admin.StackedInline,), {"model": f.modele, "extra": 0})
               for f in FICHES.values()]
