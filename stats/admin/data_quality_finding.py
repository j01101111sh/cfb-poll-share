"""Admin for DataQualityFinding."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from stats.models import DataQualityFinding


@admin.register(DataQualityFinding)
class DataQualityFindingAdmin(ReadOnlyModelAdmin[DataQualityFinding]):
    """Browse DataQualityFinding rows in the admin."""

    allow_delete = True

    list_display = ("id", "sync_run", "kind", "subject", "message")
    list_filter = ("kind",)
    search_fields = ("subject", "message")
    list_select_related = ("sync_run",)
    raw_id_fields = ("sync_run",)
