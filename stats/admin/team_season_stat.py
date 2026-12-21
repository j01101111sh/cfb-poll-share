"""Admin for TeamSeasonStat."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import TeamSeasonStat


@admin.register(TeamSeasonStat)
class TeamSeasonStatAdmin(ReadOnlyModelAdmin[TeamSeasonStat]):
    """Browse TeamSeasonStat rows in the admin."""

    allow_delete = True

    list_display = ("id", "team_season", "stat_definition", "value")
    list_select_related = ("team_season", "stat_definition")
    raw_id_fields = ("team_season", "stat_definition")
