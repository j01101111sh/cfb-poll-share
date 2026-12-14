"""Admin for PollEntry."""

from django.contrib import admin

from stats.models import PollEntry


@admin.register(PollEntry)
class PollEntryAdmin(admin.ModelAdmin[PollEntry]):
    """Browse PollEntry rows in the admin."""

    list_display = ("id", "poll", "team_season", "rank", "points", "first_place_votes")
    list_select_related = ("poll", "team_season")
    raw_id_fields = ("poll", "team_season")
