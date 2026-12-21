"""Admin for BettingLine."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import BettingLine


@admin.register(BettingLine)
class BettingLineAdmin(ReadOnlyModelAdmin[BettingLine]):
    """Browse BettingLine rows in the admin."""

    allow_delete = True

    list_display = (
        "id",
        "game",
        "sync_run",
        "provider",
        "fetched_at",
        "spread",
        "spread_open",
    )
    search_fields = ("provider",)
    list_select_related = ("game", "sync_run")
    raw_id_fields = ("game", "sync_run")
