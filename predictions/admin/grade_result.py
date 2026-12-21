"""Read-only admin for per-pick grade results and re-grade audit events."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import GradeAuditEvent, GradeResult


@admin.register(GradeResult)
class GradeResultAdmin(ReadOnlyModelAdmin[GradeResult]):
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
class GradeAuditEventAdmin(ReadOnlyModelAdmin[GradeAuditEvent]):
    """List score corrections that triggered a re-grade."""

    list_display = ("game", "previous_score_hash", "new_score_hash", "created_at")
