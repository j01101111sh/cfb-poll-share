"""Admin for TeamRating."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import TeamRating


@admin.register(TeamRating)
class TeamRatingAdmin(ReadOnlyModelAdmin[TeamRating]):
    """Browse TeamRating rows in the admin."""

    allow_delete = True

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
