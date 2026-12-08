"""The player profile page."""

from typing import Any, cast, override

from core.views.htmx_partial import HtmxTemplateView
from stats.services.player_profile_page import build_player_profile
from stats.views.query_params import flatten_query


class PlayerProfileView(HtmxTemplateView):
    """One player's season: header, percentile bars, game log, splits and trend.

    ``?season=`` picks the season and ``?stat=`` the trend stat. htmx swaps just
    the ``trend`` region when the stat changes; without JavaScript the form and
    every link load the whole page. The data is public, so anyone may view it.
    """

    template_name = "stats/player_profile.html"
    partial_name = "trend"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the profile built from the player in the URL and the query string."""
        context = super().get_context_data(**kwargs)
        # The <int:pk> URL converter guarantees an int.
        pk = cast("int", kwargs["pk"])
        context["profile"] = build_player_profile(pk, flatten_query(self.request.GET))
        return context
