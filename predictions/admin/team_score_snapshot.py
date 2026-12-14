"""Admin for TeamScoreSnapshot."""

from django.contrib import admin

from core.admin.read_only import ReadOnlyModelAdmin
from predictions.models import TeamScoreSnapshot


@admin.register(TeamScoreSnapshot)
class TeamScoreSnapshotAdmin(ReadOnlyModelAdmin[TeamScoreSnapshot]):
    """Browse TeamScoreSnapshot rows in the admin."""

    list_display = (
        "id",
        "model",
        "game",
        "score",
        "cutoff",
        "lock_number",
        "created_at",
    )
    list_select_related = ("model", "game")
    raw_id_fields = ("model", "game", "team_season", "sync_run")
