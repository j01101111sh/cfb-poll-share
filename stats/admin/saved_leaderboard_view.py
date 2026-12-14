"""Admin for SavedLeaderboardView."""

from django.contrib import admin

from stats.models import SavedLeaderboardView


@admin.register(SavedLeaderboardView)
class SavedLeaderboardViewAdmin(admin.ModelAdmin[SavedLeaderboardView]):
    """Browse SavedLeaderboardView rows in the admin."""

    list_display = ("id", "user", "name", "board", "category", "created_at")
    list_filter = ("board",)
    search_fields = ("name", "category")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
