"""Read-only admin for the model audit log."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import ModelAuditEvent


@admin.register(ModelAuditEvent)
class ModelAuditEventAdmin(ReadOnlyModelAdmin[ModelAuditEvent]):
    """List audit events; the log is append-only, so no add, change or delete."""

    list_display = ("model", "kind", "game", "occurred_at")
    list_filter = ("kind",)
    list_select_related = ("model", "game")
