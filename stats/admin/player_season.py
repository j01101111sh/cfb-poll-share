"""Admin for PlayerSeason."""

from django.contrib import admin

from stats.models import PlayerSeason


@admin.register(PlayerSeason)
class PlayerSeasonAdmin(admin.ModelAdmin[PlayerSeason]):
    """Browse PlayerSeason rows in the admin."""

    list_display = ("id", "player", "season", "position", "jersey", "class_year")
    search_fields = ("position",)
    list_select_related = ("player", "season")
    raw_id_fields = ("player", "season", "team_season")
