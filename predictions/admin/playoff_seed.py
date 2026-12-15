"""Admin for PlayoffSeed."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import PlayoffSeed


@admin.register(PlayoffSeed)
class PlayoffSeedAdmin(ReadOnlyModelAdmin[PlayoffSeed]):
    """Browse PlayoffSeed rows in the admin."""

    list_display = ("id", "field", "team_season", "seed")
    list_select_related = ("field", "team_season")
    raw_id_fields = ("field", "team_season")
