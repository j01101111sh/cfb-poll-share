"""The page of one conference."""

from typing import Any, cast, override

from django.views.generic import TemplateView

from stats.services.conference_detail import build_conference_detail
from stats.views.query_params import flatten_query


class ConferenceDetailView(TemplateView):
    """One conference's strength and member teams for a season.

    The data is public and read from the warehouse, so anyone may view it.
    Season and sort live in the query string.
    """

    template_name = "stats/conference_page.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the conference built from the URL and the query string."""
        context = super().get_context_data(**kwargs)
        context["page"] = build_conference_detail(
            cast("int", kwargs["pk"]), flatten_query(self.request.GET)
        )
        return context
