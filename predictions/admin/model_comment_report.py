"""Admin for ModelCommentReport."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import ModelCommentReport


@admin.register(ModelCommentReport)
class ModelCommentReportAdmin(ReadOnlyModelAdmin[ModelCommentReport]):
    """Browse ModelCommentReport rows in the admin."""

    list_display = ("id", "comment", "reporter", "created_at")
    list_select_related = ("comment", "reporter")
    raw_id_fields = ("comment", "reporter")
