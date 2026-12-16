"""A page for one stat: what it looks like across the teams (#601)."""

import logging
from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from rankings.services.stat_explorer import COHORTS, StatExplorer, explore_stat
from stats.models import Season

logger = logging.getLogger(__name__)


def _int(value: str) -> int | None:
    """Return ``value`` as an int, or None when blank or not a number."""
    return int(value) if value.strip().isdigit() else None


class StatExplorerView(LoginRequiredMixin, TemplateView):
    """Show one team stat by its key, with season, cohort and as-of week in the URL.

    Reads only the local warehouse. An unknown, deprecated or non-team stat is a
    404. A season with no data shows a message in the page.
    """

    template_name = "rankings/stat_explorer.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the explorer for the stat and the form choices."""
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        page: StatExplorer | None = explore_stat(
            self.kwargs["key"],
            _int(get.get("season", "")),
            get.get("cohort", "fbs"),
            _int(get.get("week", "")),
        )
        if page is None:
            raise Http404
        context.update(
            page=page,
            best_and_worst=(("Best", page.best), ("Worst", page.worst)),
            correlation_lists=(
                ("Rise together", page.positive),
                ("Move opposite", page.negative),
            ),
            seasons=Season.objects.order_by("-year").values_list("year", flat=True),
            cohorts=COHORTS,
            chart={
                "kind": "bar",
                "labels": [b.label for b in page.bins],
                "series": [{"label": "Teams", "data": [b.count for b in page.bins]}],
                "yTitle": "Teams",
            },
        )
        return context
