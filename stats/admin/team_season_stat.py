"""Admin for TeamSeasonStat."""

from django.contrib import admin

from stats.models import TeamSeasonStat


@admin.register(TeamSeasonStat)
class TeamSeasonStatAdmin(admin.ModelAdmin[TeamSeasonStat]):
    """Browse TeamSeasonStat rows in the admin."""

    list_display = ("id", "team_season", "stat_definition", "value")
    list_select_related = ("team_season", "stat_definition")
    raw_id_fields = ("team_season", "stat_definition")
