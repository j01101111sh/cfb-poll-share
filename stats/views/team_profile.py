"""The team profile page."""

from typing import Any, cast, override

from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponsePermanentRedirect,
)
from django.utils.http import url_has_allowed_host_and_scheme

from core.services.export_links import export_links
from core.services.favorites import FavoriteKind, is_favorite
from core.views.htmx_partial import HtmxTemplateView
from stats.models import Team
from stats.services.team_codes import canonical_code, resolve_code, team_path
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
    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Resolve the team, redirecting to its canonical URL when this isn't it."""
        code = kwargs.get("code")
        if isinstance(code, str):
            team = resolve_code(code)
            if team is None:
                raise Http404("No such team")
            kwargs.pop("code")
            kwargs["pk"] = team.pk
            if code != canonical_code(team):
                return self._redirect(team)
        else:
            team = Team.objects.filter(pk=kwargs["pk"]).first()
            # An unknown pk falls through to the page's own 404.
            if team is not None and canonical_code(team) is not None:
                return self._redirect(team)
        self.kwargs = kwargs
        return super().get(request, *args, **kwargs)

    def _redirect(self, team: Team) -> HttpResponsePermanentRedirect:
        """Return a 301 to ``team``'s canonical URL, keeping the query string."""
        target = team_path(team)
        query = self.request.GET.urlencode()
        if query:
            target = f"{target}?{query}"
        # The path is built from our own routes; the guard keeps it a local URL.
        if url_has_allowed_host_and_scheme(target, allowed_hosts=None):
            return HttpResponsePermanentRedirect(target)
        raise Http404("No such team")

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the profile built from the team in the URL and the query string."""
        context = super().get_context_data(**kwargs)
        # get() has replaced any code kwarg with the team pk.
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
