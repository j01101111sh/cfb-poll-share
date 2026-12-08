"""The player leaderboard page."""

from typing import Any, override

from core.services.export_links import export_links
from core.views.htmx_partial import HtmxTemplateView
from stats.services.player_leaderboard_page import build_player_leaderboard
from stats.views.query_params import flatten_query


class PlayerLeaderboardView(HtmxTemplateView):
    """Ranked player stats by category and position, with state kept in the URL.

    It shares the team board's template and htmx region. The data is public, so
    anyone may view it.
    """

    template_name = "stats/leaderboards.html"
    partial_name = "leaderboard"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the leaderboard built from the query string."""
        context = super().get_context_data(**kwargs)
        context["board"] = build_player_leaderboard(
            flatten_query(self.request.GET), self.request.user
        )
        context["export_links"] = export_links(
            "stats:player-leaderboard-export", self.request.GET
        )
        return context
