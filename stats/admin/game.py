"""Admin for Game."""

from django.contrib import admin

from stats.models import Game


@admin.register(Game)
class GameAdmin(admin.ModelAdmin[Game]):
    """Browse Game rows in the admin."""

    list_display = (
        "id",
        "season",
        "home_team_season",
        "cfbd_id",
        "week",
        "season_type",
        "start_date",
    )
    list_filter = ("season_type", "start_time_tbd", "neutral_site")
    list_select_related = ("season", "home_team_season")
    raw_id_fields = ("season", "home_team_season", "away_team_season")
