"""Download of a team's game log."""

from typing import cast, override

from django.http import HttpRequest

from core.services.export_stream import ExportTable
from core.views.export import ExportView
from stats.services.team_game_log_export import team_game_log_export
from stats.views.query_params import flatten_query


class TeamGameLogExportView(ExportView):
    """Export a team's season game log; ``?season=`` picks the year."""

    @override
    def build_export(self, request: HttpRequest, **kwargs: object) -> ExportTable:
        """Return the game log of the team in the URL."""
        # The <int:pk> URL converter guarantees an int.
        return team_game_log_export(
            cast("int", kwargs["pk"]), flatten_query(request.GET)
        )
