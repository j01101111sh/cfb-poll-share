"""Admin for SavedLeaderboardView."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import SavedLeaderboardView


@admin.register(SavedLeaderboardView)
class SavedLeaderboardViewAdmin(ReadOnlyModelAdmin[SavedLeaderboardView]):
    """Browse SavedLeaderboardView rows in the admin."""

    allow_delete = True

    list_display = ("id", "user", "name", "board", "category", "created_at")
    list_filter = ("board",)
    search_fields = ("name", "category")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
