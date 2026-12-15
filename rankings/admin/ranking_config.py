"""Admin for RankingConfig."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import RankingConfig


@admin.register(RankingConfig)
class RankingConfigAdmin(ReadOnlyModelAdmin[RankingConfig]):
    """Browse RankingConfig rows in the admin."""

    list_display = ("id", "owner", "season", "title", "slug", "cohort", "normalization")
    list_filter = ("cohort", "normalization", "missing_policy")
    search_fields = ("title", "formula")
    list_select_related = ("owner", "season")
    raw_id_fields = ("owner", "season", "conference", "forked_from", "adjusted_from")
