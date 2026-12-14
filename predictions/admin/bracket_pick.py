"""Admin for BracketPick."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import BracketPick


@admin.register(BracketPick)
class BracketPickAdmin(ReadOnlyModelAdmin[BracketPick]):
    """Browse BracketPick rows in the admin."""

    list_display = (
        "id",
        "bracket",
        "home_team_season",
        "slot",
        "round",
        "home_seed",
        "away_seed",
    )
    list_filter = ("toss_up",)
    search_fields = ("slot", "home_from")
    list_select_related = ("bracket", "home_team_season")
    raw_id_fields = (
        "bracket",
        "home_team_season",
        "away_team_season",
        "picked_team_season",
    )
