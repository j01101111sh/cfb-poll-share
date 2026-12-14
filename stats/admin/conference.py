"""Admin for Conference."""

from django.contrib import admin

from stats.models import Conference


@admin.register(Conference)
class ConferenceAdmin(admin.ModelAdmin[Conference]):
    """Browse Conference rows in the admin."""

    list_display = ("id", "cfbd_id", "name", "short_name", "abbreviation")
    list_filter = ("classification",)
    search_fields = ("name", "short_name")
