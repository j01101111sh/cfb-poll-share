"""The head-to-head matchup page."""

from typing import Any, override

from django.views.generic import TemplateView

from stats.services.matchup_page import build_matchup
from stats.views.query_params import flatten_query


class MatchupView(TemplateView):
    """Two teams side by side, with an optional model projection.

    Everything is in the query string (``team``, ``vs``, ``season``, ``model``,
    ``site``), so a comparison is shared by copying its URL. The stats are
    public; the projection needs a signed-in member (see the service).
    """

    template_name = "stats/matchup.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the comparison built from the query string and the viewer."""
        context = super().get_context_data(**kwargs)
        context["matchup"] = build_matchup(
            flatten_query(self.request.GET), self.request.user
        )
        return context
