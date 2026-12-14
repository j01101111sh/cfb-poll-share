"""Admin for GroupPollPick."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import GroupPollPick


@admin.register(GroupPollPick)
class GroupPollPickAdmin(ReadOnlyModelAdmin[GroupPollPick]):
    """Browse GroupPollPick rows in the admin."""

    list_display = ("id", "ballot", "team_season", "rank")
    list_select_related = ("ballot", "team_season")
    raw_id_fields = ("ballot", "team_season")
