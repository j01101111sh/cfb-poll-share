"""Admin for PlayerGameStat."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import PlayerGameStat


@admin.register(PlayerGameStat)
class PlayerGameStatAdmin(ReadOnlyModelAdmin[PlayerGameStat]):
    """Browse PlayerGameStat rows in the admin."""

    allow_delete = True

    list_display = ("id", "game", "player_season", "value")
    list_select_related = ("game", "player_season")
    raw_id_fields = ("game", "player_season", "stat_definition")
