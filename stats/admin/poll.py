"""Admin for Poll."""

from django.contrib import admin

from stats.models import Poll


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin[Poll]):
    """Browse Poll rows in the admin."""

    list_display = ("id", "season", "season_type", "week", "poll_type", "first_seen_at")
    list_filter = ("season_type", "poll_type")
    list_select_related = ("season",)
    raw_id_fields = ("season",)
