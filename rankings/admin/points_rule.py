"""Admin for PointsRule."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import PointsRule


@admin.register(PointsRule)
class PointsRuleAdmin(ReadOnlyModelAdmin[PointsRule]):
    """Browse PointsRule rows in the admin."""

    list_display = (
        "id",
        "config",
        "stat",
        "position",
        "kind",
        "comparison",
        "threshold",
        "tier",
    )
    list_filter = ("kind", "comparison")
    list_select_related = ("config", "stat")
    raw_id_fields = ("config", "stat", "opponent_conference")
