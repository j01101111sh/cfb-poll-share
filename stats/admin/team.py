"""Admin for Team."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import Team


@admin.register(Team)
class TeamAdmin(ReadOnlyModelAdmin[Team]):
    """Browse Team rows in the admin."""

    allow_delete = True

    list_display = ("id", "cfbd_id", "school", "mascot", "abbreviation")
    search_fields = ("school", "mascot")
