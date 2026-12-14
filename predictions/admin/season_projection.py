"""Admin for SeasonProjection."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import SeasonProjection


@admin.register(SeasonProjection)
class SeasonProjectionAdmin(ReadOnlyModelAdmin[SeasonProjection]):
    """Browse SeasonProjection rows in the admin."""

    list_display = ("id", "model", "season", "as_of", "runs", "seed", "games_simulated")
    list_select_related = ("model", "season")
    raw_id_fields = ("model", "season")
