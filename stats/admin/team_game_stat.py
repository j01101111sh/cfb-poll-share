"""Admin for TeamGameStat."""

from django.contrib import admin

from stats.models import TeamGameStat


@admin.register(TeamGameStat)
class TeamGameStatAdmin(admin.ModelAdmin[TeamGameStat]):
    """Browse TeamGameStat rows in the admin."""

    list_display = ("id", "game", "team_season", "value")
    list_select_related = ("game", "team_season")
    raw_id_fields = ("game", "team_season", "stat_definition")
