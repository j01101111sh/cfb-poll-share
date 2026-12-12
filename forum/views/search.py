"""Search forum threads and posts."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.views.generic import TemplateView

from forum.services.queries import clean_search_term, search_threads

PAGE_SIZE = 20


class ForumSearchView(LoginRequiredMixin, TemplateView):
    """List the threads the member may open that match ``?q=``."""

    template_name = "forum/search.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the cleaned query and the requested page of matches."""
        context = super().get_context_data(**kwargs)
        raw = self.request.GET.get("q", "")
        term = clean_search_term(raw)
        context["query"] = raw.strip()
        context["searched"] = bool(term)
        paginator = Paginator(search_threads(self.request.user, raw), PAGE_SIZE)
        context["page_obj"] = paginator.get_page(self.request.GET.get("page"))
        return context
