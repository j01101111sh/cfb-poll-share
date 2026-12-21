"""Admin for Poll."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import Poll


@admin.register(Poll)
class PollAdmin(ReadOnlyModelAdmin[Poll]):
    """Browse Poll rows in the admin."""

    allow_delete = True

    list_display = ("id", "season", "season_type", "week", "poll_type", "first_seen_at")
    list_filter = ("season_type", "poll_type")
    list_select_related = ("season",)
    raw_id_fields = ("season",)
