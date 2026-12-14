"""Admin for LeaderboardColumnPreference."""

from django.contrib import admin

from stats.models import LeaderboardColumnPreference


@admin.register(LeaderboardColumnPreference)
class LeaderboardColumnPreferenceAdmin(admin.ModelAdmin[LeaderboardColumnPreference]):
    """Browse LeaderboardColumnPreference rows in the admin."""

    list_display = ("id", "user", "board", "category", "updated_at")
    list_filter = ("board",)
    search_fields = ("category",)
    list_select_related = ("user",)
    raw_id_fields = ("user",)
