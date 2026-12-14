"""Admin for Pick."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import Pick


@admin.register(Pick)
class PickAdmin(ReadOnlyModelAdmin[Pick]):
    """Browse Pick rows in the admin."""

    list_display = (
        "id",
        "model",
        "game",
        "status",
        "no_pick_reason",
        "margin",
        "pick_home",
    )
    list_filter = ("status", "no_pick_reason", "pick_home")
    search_fields = ("line_provider",)
    list_select_related = ("model", "game")
    raw_id_fields = (
        "model",
        "game",
        "home_snapshot",
        "away_snapshot",
        "ap_poll",
        "cfp_poll",
        "sync_run",
    )
