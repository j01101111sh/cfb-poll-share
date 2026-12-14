"""Admin for RankingStage."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import RankingStage


@admin.register(RankingStage)
class RankingStageAdmin(ReadOnlyModelAdmin[RankingStage]):
    """Browse RankingStage rows in the admin."""

    list_display = ("id", "config", "position", "name", "formula")
    search_fields = ("name", "formula")
    list_select_related = ("config",)
    raw_id_fields = ("config",)
