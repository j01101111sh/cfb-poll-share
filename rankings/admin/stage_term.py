"""Admin for StageTerm."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import StageTerm


@admin.register(StageTerm)
class StageTermAdmin(ReadOnlyModelAdmin[StageTerm]):
    """Browse StageTerm rows in the admin."""

    list_display = ("id", "stage", "stat", "position", "weight")
    list_select_related = ("stage", "stat")
    raw_id_fields = ("stage", "stat", "input_stage")
