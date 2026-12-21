"""Admin for Conference."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import Conference


@admin.register(Conference)
class ConferenceAdmin(ReadOnlyModelAdmin[Conference]):
    """Browse Conference rows in the admin."""

    allow_delete = True

    list_display = ("id", "cfbd_id", "name", "short_name", "abbreviation")
    list_filter = ("classification",)
    search_fields = ("name", "short_name")
