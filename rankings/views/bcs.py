"""The BCS-style comparison page."""

import logging
from typing import Any, cast, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.views.generic import TemplateView

from accounts.models import User
from rankings.models import RankingConfig
from rankings.services.bcs_comparison import build_comparison, comparison_table
from rankings.services.ranking_results import choose_week, poll_weeks
from stats.models import Poll

logger = logging.getLogger(__name__)


class BcsComparisonView(LoginRequiredMixin, TemplateView):
    """Show the BCS-style order for a season and week beside a ranking and the final AP poll.

    Parameters: ``season`` (a year, default the newest with a poll), ``week``
    (default the latest) and ``ranking`` (a permalink slug the member may open).
    A ranking the member may not open is a 403, and one for another season or
    week shows an explanation instead of a comparison. Anonymous visitors are
    sent to sign in.
    """

    template_name = "rankings/bcs.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the season and week choices and, when possible, the comparison."""
        context = super().get_context_data(**kwargs)
        # Poll has a default ordering that DISTINCT would otherwise include,
        # so clear it to get one row per season.
        seasons = sorted(
            Poll.objects.order_by().values_list("season_id", flat=True).distinct(),
            reverse=True,
        )
        requested = self.request.GET.get("season", "")
        season = (
            int(requested)
            if requested.isdigit() and int(requested) in seasons
            else None
        )
        if season is None and seasons:
            season = seasons[0]
        context.update(seasons=seasons, season=season, comparison=None, table=None)
        if season is None:
            return context
        weeks = poll_weeks(season)
        week = choose_week(weeks, self.request.GET.get("week", ""))
        slug = self.request.GET.get("ranking", "").strip()
        ranking = RankingConfig.objects.filter(slug=slug).first() if slug else None
        context.update(
            weeks=weeks,
            week=week,
            ranking_slug=slug,
            ranking_missing=bool(slug) and ranking is None,
        )
        if week is None:
            return context
        user = cast("User", self.request.user)
        try:
            comparison = build_comparison(user, season, week, ranking)
        except ValidationError as error:
            context["error"] = " ".join(error.messages)
            comparison = build_comparison(user, season, week)
        context.update(comparison=comparison, table=comparison_table(comparison))
        return context
