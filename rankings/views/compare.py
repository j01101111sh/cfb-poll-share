"""The two-ranking comparison page."""

import logging
from typing import Any, cast, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.views.generic import TemplateView

from accounts.models import User
from rankings.models import RankingConfig
from rankings.services.compare import build_comparison, gap_table
from rankings.services.compute import resolve_season
from rankings.services.ranking_results import poll_weeks

logger = logging.getLogger(__name__)


class RankingCompareView(LoginRequiredMixin, TemplateView):
    """Compare two rankings the member may open.

    Parameters: ``a`` and ``b`` (permalink slugs), ``week_a`` and ``week_b`` (a
    poll week, default the latest) and ``team`` (a team season id for the
    trajectory chart) and ``trajectory=1`` (build the chart, which is slow). A ranking the member may not open is a 403; a slug that
    names nothing, or rankings of different seasons, show a message instead.
    Anonymous visitors are sent to sign in.
    """

    template_name = "rankings/compare.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the form state and, when both rankings resolve, the comparison."""
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        slug_a, slug_b = get.get("a", "").strip(), get.get("b", "").strip()
        found = {
            c.slug: c for c in RankingConfig.objects.filter(slug__in=[slug_a, slug_b])
        }
        config_a, config_b = found.get(slug_a), found.get(slug_b)
        missing = [
            label
            for label, slug, config in (
                ("A", slug_a, config_a),
                ("B", slug_b, config_b),
            )
            if slug and config is None
        ]
        # The week choices come from the first ranking's season.
        weeks = poll_weeks(resolve_season(config_a)) if config_a else ()
        context.update(
            slug_a=slug_a,
            slug_b=slug_b,
            week_a=get.get("week_a", ""),
            week_b=get.get("week_b", ""),
            weeks=weeks,
            missing=missing,
            comparison=None,
            gaps=None,
            error="",
        )
        if config_a is None or config_b is None:
            return context
        team = get.get("team", "")
        try:
            comparison = build_comparison(
                cast("User", self.request.user),
                config_a,
                config_b,
                context["week_a"],
                context["week_b"],
                int(team) if team.isdigit() else None,
                trajectory=get.get("trajectory") == "1",
            )
        except ValidationError as error:
            context["error"] = " ".join(error.messages)
            return context
        context.update(comparison=comparison, gaps=gap_table(comparison))
        return context
