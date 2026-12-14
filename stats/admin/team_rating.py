"""Admin for TeamRating."""

from django.contrib import admin

from stats.models import TeamRating


@admin.register(TeamRating)
class TeamRatingAdmin(admin.ModelAdmin[TeamRating]):
    """Browse TeamRating rows in the admin."""

    list_display = (
        "id",
        "season",
        "team_season",
        "season_type",
        "week",
        "system",
        "value",
    )
    list_filter = ("season_type", "system")
    list_select_related = ("season", "team_season")
    raw_id_fields = ("season", "team_season")
