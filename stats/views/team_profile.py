"""The team profile page."""

from typing import Any, cast, override

from core.services.export_links import export_links
from core.services.favorites import FavoriteKind, is_favorite
from core.views.htmx_partial import HtmxTemplateView
from stats.services.team_profile_page import build_team_profile
from stats.views.query_params import flatten_query


class TeamProfileView(HtmxTemplateView):
    """One team's season: header, percentile bars, game log, splits and trend.

    ``?season=`` picks the season and ``?stat=`` the trend stat. htmx swaps just
    the ``trend`` region when the stat changes; without JavaScript the form and
    every link load the whole page. The data is public, so anyone may view it.
    """

    template_name = "stats/team_profile.html"
    partial_name = "trend"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the profile built from the team in the URL and the query string."""
        context = super().get_context_data(**kwargs)
        # The <int:pk> URL converter guarantees an int.
        pk = cast("int", kwargs["pk"])
        profile = build_team_profile(pk, flatten_query(self.request.GET))
        context["profile"] = profile
        user = self.request.user
        context["show_pins"] = user.is_authenticated
        context["team_pinned"] = is_favorite(user, FavoriteKind.TEAM, pk)
        context["conference_pinned"] = (
            profile.conference_id is not None
            and is_favorite(user, FavoriteKind.CONFERENCE, profile.conference_id)
        )
        context["export_links"] = export_links(
            "stats:team-game-log-export",
            {} if profile.season is None else {"season": str(profile.season)},
            pk,
        )
        return context
