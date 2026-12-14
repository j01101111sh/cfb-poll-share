"""Admin for GroupPollRelease."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import GroupPollRelease


@admin.register(GroupPollRelease)
class GroupPollReleaseAdmin(ReadOnlyModelAdmin[GroupPollRelease]):
    """Browse GroupPollRelease rows in the admin."""

    list_display = ("id", "season", "season_type", "week", "created_at")
    list_filter = ("season_type",)
    list_select_related = ("season",)
    raw_id_fields = ("season",)
