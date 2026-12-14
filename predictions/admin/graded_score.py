"""Admin for GradedScore."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import GradedScore


@admin.register(GradedScore)
class GradedScoreAdmin(ReadOnlyModelAdmin[GradedScore]):
    """Browse GradedScore rows in the admin."""

    list_display = ("id", "game", "score_hash", "graded_at")
    search_fields = ("score_hash",)
    list_select_related = ("game",)
    raw_id_fields = ("game",)
