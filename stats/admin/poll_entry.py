"""Admin for PollEntry."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import PollEntry


@admin.register(PollEntry)
class PollEntryAdmin(ReadOnlyModelAdmin[PollEntry]):
    """Browse PollEntry rows in the admin."""

    allow_delete = True

    list_display = ("id", "poll", "team_season", "rank", "points", "first_place_votes")
    list_select_related = ("poll", "team_season")
    raw_id_fields = ("poll", "team_season")
