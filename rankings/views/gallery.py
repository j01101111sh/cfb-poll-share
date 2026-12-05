"""The public rankings gallery."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator

from core.views.htmx_partial import HtmxTemplateView
from rankings.services.gallery import (
    GallerySort,
    build_entry,
    gallery_queryset,
    parse_sort,
)

PAGE_SIZE = 20


class RankingGalleryView(LoginRequiredMixin, HtmxTemplateView):
    """List ``instance_public`` rankings, newest or most forked first.

    Sorting and paging are plain links, so the page works without JavaScript;
    htmx swaps in just the list. Anonymous visitors are sent to sign in.
    """

    template_name = "rankings/gallery.html"
    partial_name = "gallery_list"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the requested page of gallery entries and the active sort."""
        context = super().get_context_data(**kwargs)
        sort = parse_sort(self.request.GET.get("sort"))
        paginator = Paginator(gallery_queryset(self.request.user, sort), PAGE_SIZE)
        page = paginator.get_page(self.request.GET.get("page"))
        context["page_obj"] = page
        context["entries"] = [build_entry(self.request.user, c) for c in page]
        context["sort"] = sort.value
        context["sorts"] = (
            (GallerySort.NEWEST.value, "Newest"),
            (GallerySort.MOST_FORKED.value, "Most forked"),
        )
        return context
