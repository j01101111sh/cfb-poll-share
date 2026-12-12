"""Choose which of your rankings is your official ballot."""

import logging
from typing import Any, cast, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.views.generic import TemplateView

from accounts.models import User
from rankings.models import Ballot, RankingConfig
from rankings.services.access import owned_rankings
from rankings.services.compute import resolve_season
from rankings.services.group_poll import designate_ballot
from stats.models import Season
from stats.services.season import current_season

logger = logging.getLogger(__name__)


class GroupPollBallotView(LoginRequiredMixin, TemplateView):
    """Show the signed-in member's ballot for a season and let them change it.

    A member sees and sets only their own ballot; a ranking they do not own is
    refused with 403. ``?season=`` chooses the season (default the current one).
    """

    template_name = "rankings/group_poll_ballot.html"

    def _season(self, raw: str) -> int:
        """Return the season asked for, or the current one."""
        if raw.isdigit() and Season.objects.filter(pk=int(raw)).exists():
            return int(raw)
        return current_season()

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the member's rankings for the season and their current ballot."""
        context = super().get_context_data(**kwargs)
        user = cast("User", self.request.user)
        season = self._season(self.request.GET.get("season", ""))
        ballot = Ballot.objects.filter(voter=user, season_id=season).first()
        choices = [
            r
            for r in owned_rankings(user).filter(hidden_by_staff=False)
            if resolve_season(r) == season
        ]
        context.update(
            season=season,
            ballot=ballot,
            choices=choices,
            seasons=list(Season.objects.values_list("year", flat=True)),
        )
        return context

    def post(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Designate the posted ranking, or clear the ballot when none is chosen."""
        user = cast("User", request.user)
        season_raw = request.POST.get("season", "")
        if not season_raw.isdigit():
            raise Http404
        season = int(season_raw)
        slug = request.POST.get("ranking", "")
        ranking: RankingConfig | None = None
        if slug:
            try:
                ranking = RankingConfig.objects.get(slug=slug)
            except RankingConfig.DoesNotExist:
                raise Http404 from None
        try:
            designate_ballot(user, season, ranking)
        except PermissionDenied:
            raise
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Ballot saved." if ranking else "Ballot cleared.")
        return HttpResponseRedirect(
            f"{reverse('rankings:group_poll_ballot')}?season={season}"
        )
