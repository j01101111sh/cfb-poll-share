"""The conference strength page."""

from typing import Any, override

from django.views.generic import TemplateView

from stats.services.conference_page import build_conference_page
from stats.views.query_params import flatten_query


class ConferenceStrengthView(TemplateView):
    """Every FBS conference in a season, ranked by non-conference results.

    The data is public and read from the warehouse, so anyone may view it.
    Season and sort live in the query string.
    """

    template_name = "stats/conferences.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the table built from the query string."""
        context = super().get_context_data(**kwargs)
        context["page"] = build_conference_page(flatten_query(self.request.GET))
        return context
