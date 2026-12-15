"""Admin for RankingComponent."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import RankingComponent


@admin.register(RankingComponent)
class RankingComponentAdmin(ReadOnlyModelAdmin[RankingComponent]):
    """Browse RankingComponent rows in the admin."""

    list_display = ("id", "config", "stat", "weight")
    list_select_related = ("config", "stat")
    raw_id_fields = ("config", "stat")
