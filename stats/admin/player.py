"""Admin for Player."""

from django.contrib import admin

from stats.models import Player


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin[Player]):
    """Browse Player rows in the admin."""

    list_display = ("id", "cfbd_id", "name")
    search_fields = ("cfbd_id", "name")
