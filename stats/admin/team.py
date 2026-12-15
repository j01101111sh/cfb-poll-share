"""Admin for Team."""

from django.contrib import admin

from stats.models import Team


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin[Team]):
    """Browse Team rows in the admin."""

    list_display = ("id", "cfbd_id", "school", "mascot", "abbreviation")
    search_fields = ("school", "mascot")
