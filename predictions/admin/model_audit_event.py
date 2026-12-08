"""Read-only admin for the model audit log."""

from typing import override

from django.contrib import admin
from django.http import HttpRequest

from predictions.models import ModelAuditEvent


@admin.register(ModelAuditEvent)
class ModelAuditEventAdmin(admin.ModelAdmin[ModelAuditEvent]):
    """List audit events; nobody can add, change or delete one here."""

    list_display = ("model", "kind", "game", "occurred_at")
    list_filter = ("kind",)
    list_select_related = ("model", "game")

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        """Refuse adds: only the services write events."""
        return False

    @override
    def has_change_permission(
        self, request: HttpRequest, obj: ModelAuditEvent | None = None
    ) -> bool:
        """Refuse edits: the log is append-only."""
        return False

    @override
    def has_delete_permission(
        self, request: HttpRequest, obj: ModelAuditEvent | None = None
    ) -> bool:
        """Refuse deletes: the log is append-only."""
        return False
