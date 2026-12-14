"""Admin for QuotaSnapshot."""

from django.contrib import admin

from stats.models import QuotaSnapshot


@admin.register(QuotaSnapshot)
class QuotaSnapshotAdmin(admin.ModelAdmin[QuotaSnapshot]):
    """Browse QuotaSnapshot rows in the admin."""

    list_display = ("id", "sync_run", "taken_at", "source", "limit", "used")
    list_filter = ("source",)
    list_select_related = ("sync_run",)
    raw_id_fields = ("sync_run",)
