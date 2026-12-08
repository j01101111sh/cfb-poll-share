"""Download of the player leaderboard."""

from typing import override

from django.http import HttpRequest

from core.services.export_stream import ExportTable
from core.views.export import ExportView
from stats.services.leaderboard_export import leaderboard_export
from stats.views.query_params import flatten_query


class PlayerLeaderboardExportView(ExportView):
    """Export the player leaderboard with the page's filters."""

    @override
    def build_export(self, request: HttpRequest, **kwargs: object) -> ExportTable:
        """Return every ranked player for the filters in the query string."""
        return leaderboard_export("player", flatten_query(request.GET))
