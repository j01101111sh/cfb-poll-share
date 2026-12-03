"""The public home page."""

from typing import Any, override

from django.conf import settings
from django.views.generic import TemplateView

from core.services.home_content import DESCRIPTION, STEPS, feature_links


class HomeView(TemplateView):
    """Explain what the site does and point to each section.

    The page is public and has no per-user content, so every visitor sees the
    same thing.
    """

    template_name = "core/home.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the site name, description, feature cards and steps to the context."""
        context = super().get_context_data(**kwargs)
        context["site_name"] = settings.SITE_NAME
        context["page_description"] = DESCRIPTION
        context["features"] = feature_links()
        context["steps"] = STEPS
        return context
