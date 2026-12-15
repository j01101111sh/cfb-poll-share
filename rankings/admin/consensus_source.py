"""Admin for ConsensusSource."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from rankings.models import ConsensusSource


@admin.register(ConsensusSource)
class ConsensusSourceAdmin(ReadOnlyModelAdmin[ConsensusSource]):
    """Browse ConsensusSource rows in the admin."""

    list_display = (
        "id",
        "config",
        "source",
        "kind",
        "poll_type",
        "source_title",
        "rating_system",
    )
    list_filter = ("kind", "poll_type", "rating_system")
    search_fields = ("source_title",)
    list_select_related = ("config", "source")
    raw_id_fields = ("config", "source")
