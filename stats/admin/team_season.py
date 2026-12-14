"""Admin for TeamSeason."""

from django.contrib import admin

from stats.models import TeamSeason


@admin.register(TeamSeason)
class TeamSeasonAdmin(admin.ModelAdmin[TeamSeason]):
    """Browse TeamSeason rows in the admin."""

    list_display = ("id", "team", "season", "classification")
    list_filter = ("classification",)
    list_select_related = ("team", "season")
    raw_id_fields = ("team", "season", "conference")
