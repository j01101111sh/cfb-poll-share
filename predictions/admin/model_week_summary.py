"""Admin for ModelWeekSummary."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import ModelWeekSummary


@admin.register(ModelWeekSummary)
class ModelWeekSummaryAdmin(ReadOnlyModelAdmin[ModelWeekSummary]):
    """Browse ModelWeekSummary rows in the admin."""

    list_display = (
        "id",
        "model",
        "season",
        "graded",
        "su_correct",
        "close_graded",
        "close_su_correct",
    )
    list_filter = ("season_type",)
    list_select_related = ("model", "season")
    raw_id_fields = ("model", "season")
