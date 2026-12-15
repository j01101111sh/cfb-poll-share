"""Admin for ManualRankingEntry."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import ManualRankingEntry


@admin.register(ManualRankingEntry)
class ManualRankingEntryAdmin(ReadOnlyModelAdmin[ManualRankingEntry]):
    """Browse ManualRankingEntry rows in the admin."""

    list_display = (
        "id",
        "config",
        "team",
        "position",
        "note",
        "computed_rank",
        "pinned",
    )
    list_filter = ("pinned",)
    search_fields = ("note",)
    list_select_related = ("config", "team")
    raw_id_fields = ("config", "team")
