"""Admin for PlayerSeasonStat."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import PlayerSeasonStat


@admin.register(PlayerSeasonStat)
class PlayerSeasonStatAdmin(ReadOnlyModelAdmin[PlayerSeasonStat]):
    """Browse PlayerSeasonStat rows in the admin."""

    allow_delete = True

    list_display = ("id", "player_season", "stat_definition", "value")
    list_select_related = ("player_season", "stat_definition")
    raw_id_fields = ("player_season", "stat_definition")
