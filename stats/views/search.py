"""The team and player search page and its live results."""

from typing import Any, override

from core.views.htmx_partial import HtmxTemplateView
from stats.services.search import search


class SearchView(HtmxTemplateView):
    """Show matches for ``?q=``; htmx swaps in just the results list.

    Without JavaScript the header form submits here and gets the full page,
    so search works everywhere. Results are public data, so anyone may search.
    """

    template_name = "stats/search.html"
    partial_name = "results"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the query and what it found."""
        context = super().get_context_data(**kwargs)
        results = search(self.request.GET.get("q", ""))
        context["results"] = results
        context["query"] = results.query
        return context
