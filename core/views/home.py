"""The site root."""

from typing import Any, override

from django.urls import reverse
from django.views.generic import TemplateView

from core.services.home_page import build_home


class HomeView(TemplateView):
    """The landing page at ``/``: what the site does and a peek at live data.

    Open to everyone. Sign-in and first-admin setup both land here.
    """

    template_name = "core/home.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the home page content for the current viewer."""
        context = super().get_context_data(**kwargs)
        context["home"] = build_home(self.request.user)
        context["login_url"] = reverse("accounts:login")
        context["ranking_new_url"] = reverse("rankings:new")
        return context
