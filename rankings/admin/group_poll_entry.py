"""Admin for GroupPollEntry."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import GroupPollEntry


@admin.register(GroupPollEntry)
class GroupPollEntryAdmin(ReadOnlyModelAdmin[GroupPollEntry]):
    """Browse GroupPollEntry rows in the admin."""

    list_display = (
        "id",
        "release",
        "team_season",
        "rank",
        "points",
        "first_place_votes",
        "voters",
    )
    list_select_related = ("release", "team_season")
    raw_id_fields = ("release", "team_season")
