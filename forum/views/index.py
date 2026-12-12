"""The forum home: the list of categories."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from forum.services.queries import categories_with_counts


class ForumIndexView(LoginRequiredMixin, TemplateView):
    """List every category with the number of threads the member can open."""

    template_name = "forum/index.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the categories."""
        context = super().get_context_data(**kwargs)
        context["categories"] = categories_with_counts(self.request.user)
        return context
