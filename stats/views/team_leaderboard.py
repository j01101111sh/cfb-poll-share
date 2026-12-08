"""The team leaderboard page."""

from typing import Any, override

from core.services.export_links import export_links
from core.views.htmx_partial import HtmxTemplateView
from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.views.query_params import flatten_query


class TeamLeaderboardView(HtmxTemplateView):
    """Ranked team stats by category, with sort and filters kept in the URL.

    htmx swaps just the ``leaderboard`` region; without JavaScript every link
    and the filter form load the full page. The data is public, so anyone may
    view it.
    """

    template_name = "stats/leaderboards.html"
    partial_name = "leaderboard"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the leaderboard built from the query string."""
        context = super().get_context_data(**kwargs)
        context["board"] = build_team_leaderboard(
            flatten_query(self.request.GET), self.request.user
        )
        context["export_links"] = export_links(
            "stats:leaderboard-export", self.request.GET
        )
        return context
