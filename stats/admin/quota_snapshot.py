"""Admin for QuotaSnapshot."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import QuotaSnapshot


@admin.register(QuotaSnapshot)
class QuotaSnapshotAdmin(ReadOnlyModelAdmin[QuotaSnapshot]):
    """Browse QuotaSnapshot rows in the admin."""

    allow_delete = True

    list_display = ("id", "sync_run", "taken_at", "source", "limit", "used")
    list_filter = ("source",)
    list_select_related = ("sync_run",)
    raw_id_fields = ("sync_run",)
