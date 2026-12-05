"""The player leaderboard page."""

from typing import Any, override

from core.views.htmx_partial import HtmxTemplateView
from stats.services.player_leaderboard_page import build_player_leaderboard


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
        context["board"] = build_player_leaderboard(self.request.GET.dict())
        return context
