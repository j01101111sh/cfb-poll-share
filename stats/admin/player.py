"""Admin for Player."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import Player


@admin.register(Player)
class PlayerAdmin(ReadOnlyModelAdmin[Player]):
    """Browse Player rows in the admin."""

    allow_delete = True

    list_display = ("id", "cfbd_id", "name")
    search_fields = ("cfbd_id", "name")
