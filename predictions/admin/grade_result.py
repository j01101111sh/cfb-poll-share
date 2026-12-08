"""Read-only admin for per-pick grade results and re-grade audit events."""

from typing import override

from django.contrib import admin
from django.http import HttpRequest

from predictions.models import GradeAuditEvent, GradeResult


class ReadOnlyAdmin[T: GradeResult | GradeAuditEvent](admin.ModelAdmin[T]):
    """Grading owns these rows, so staff can look but not add, change or delete."""

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        """Refuse adds: only grading writes these rows."""
        return False

    @override
    def has_change_permission(self, request: HttpRequest, obj: T | None = None) -> bool:
        """Refuse edits: a result is recomputed from the score, never hand-set."""
        return False

    @override
    def has_delete_permission(self, request: HttpRequest, obj: T | None = None) -> bool:
        """Refuse deletes: the grading record is kept."""
        return False


@admin.register(GradeResult)
class GradeResultAdmin(ReadOnlyAdmin[GradeResult]):
    """List graded and excluded picks."""

    list_display = (
        "model",
        "game",
        "su_correct",
        "exclusion_reason",
        "abs_margin_error",
        "brier",
    )
    list_filter = ("exclusion_reason", "su_correct")
    list_select_related = ("model", "game")


@admin.register(GradeAuditEvent)
class GradeAuditEventAdmin(ReadOnlyAdmin[GradeAuditEvent]):
    """List score corrections that triggered a re-grade."""

    list_display = ("game", "previous_score_hash", "new_score_hash", "created_at")
