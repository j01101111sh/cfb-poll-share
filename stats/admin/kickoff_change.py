"""Admin for KickoffChange."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import KickoffChange


@admin.register(KickoffChange)
class KickoffChangeAdmin(ReadOnlyModelAdmin[KickoffChange]):
    """Browse KickoffChange rows in the admin."""

    allow_delete = True

    list_display = (
        "id",
        "game",
        "sync_run",
        "changed_at",
        "previous_start_date",
        "new_start_date",
        "previous_start_time_tbd",
    )
    list_filter = ("previous_start_time_tbd", "new_start_time_tbd")
    list_select_related = ("game", "sync_run")
    raw_id_fields = ("game", "sync_run")
