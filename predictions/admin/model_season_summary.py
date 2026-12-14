"""Admin for ModelSeasonSummary."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import ModelSeasonSummary


@admin.register(ModelSeasonSummary)
class ModelSeasonSummaryAdmin(ReadOnlyModelAdmin[ModelSeasonSummary]):
    """Browse ModelSeasonSummary rows in the admin."""

    list_display = (
        "id",
        "model",
        "season",
        "graded",
        "su_correct",
        "close_graded",
        "close_su_correct",
    )
    list_select_related = ("model", "season")
    raw_id_fields = ("model", "season")
