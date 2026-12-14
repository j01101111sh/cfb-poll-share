"""Admin for HumanBracketPick."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import HumanBracketPick


@admin.register(HumanBracketPick)
class HumanBracketPickAdmin(ReadOnlyModelAdmin[HumanBracketPick]):
    """Browse HumanBracketPick rows in the admin."""

    list_display = ("id", "bracket", "picked_team_season", "slot")
    search_fields = ("slot",)
    list_select_related = ("bracket", "picked_team_season")
    raw_id_fields = ("bracket", "picked_team_season")
