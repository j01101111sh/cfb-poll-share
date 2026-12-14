"""Admin for the sync ledger, with a link to each run's API calls."""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import SyncRun


@admin.register(SyncRun)
class SyncRunAdmin(ReadOnlyModelAdmin[SyncRun]):
    """Every sync run. The ledger is history, so rows are read-only."""

    date_hierarchy = "started_at"
    list_display = (
        "id",
        "kind",
        "season",
        "week",
        "status",
        "started_at",
        "finished_at",
        "calls_used",
        "rows_upserted",
        "failed_resource",
    )
    list_filter = ("kind", "status", "season")
    search_fields = ("error", "failed_resource")
    raw_id_fields = ("resumed_from",)
    readonly_fields = ("calls_link",)

    @admin.display(description="API calls")
    def calls_link(self, obj: SyncRun) -> SafeString:
        """Link to the ops page listing this run's calls and responses."""
        return format_html(
            '<a href="{}">View API calls and responses</a>',
            reverse("core:ops-sync-run", args=[obj.pk]),
        )
