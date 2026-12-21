"""Admin for TeamSeason."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import TeamSeason


@admin.register(TeamSeason)
class TeamSeasonAdmin(ReadOnlyModelAdmin[TeamSeason]):
    """Browse TeamSeason rows in the admin."""

    allow_delete = True

    list_display = ("id", "team", "season", "classification")
    list_filter = ("classification",)
    list_select_related = ("team", "season")
    raw_id_fields = ("team", "season", "conference")
