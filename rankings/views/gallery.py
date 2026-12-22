"""The public rankings gallery."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator

from core.views.htmx_partial import HtmxTemplateView
from rankings.forms.gallery_filter import GalleryFilterForm
from rankings.services.gallery import (
    GallerySort,
    GalleryTab,
    build_entry,
    featured_ranking,
    gallery_queryset,
    latest_rankings,
    owned_queryset,
    parse_sort,
    parse_tab,
)
from rankings.services.gallery_filter import apply_filters
from rankings.services.ranking_types import available_ranking_types

PAGE_SIZE = 20


class RankingGalleryView(LoginRequiredMixin, HtmxTemplateView):
    """Show the rankings page: explore, all shared rankings, or the viewer's own.

    The all tab lists ``instance_public`` rankings, newest or most forked first.
    Sorting and paging are plain links, so the page works without JavaScript;
    htmx swaps in just the list. Anonymous visitors are sent to sign in.
    """

    template_name = "rankings/gallery.html"
    partial_name = "gallery_list"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the active tab and what that tab lists."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        tab = parse_tab(self.request.GET.get("tab"))
        context["tab"] = tab.value
        context["ranking_types"] = available_ranking_types()
        context["tabs"] = (
            (GalleryTab.EXPLORE.value, "Explore"),
            (GalleryTab.ALL.value, "All rankings"),
            (GalleryTab.MINE.value, "My rankings"),
        )
        if tab is GalleryTab.EXPLORE:
            featured = featured_ranking(user)
            context["featured"] = featured
            context["latest"] = latest_rankings(
                user, exclude_pk=featured.entry.config.pk if featured else None
            )
            return context
        sort = parse_sort(self.request.GET.get("sort"))
        form = GalleryFilterForm(
            {**self.request.GET.dict(), "tab": tab.value, "sort": sort.value}
        )
        filters = form.filters()
        queryset = apply_filters(
            owned_queryset(user)
            if tab is GalleryTab.MINE
            else gallery_queryset(user, sort),
            filters,
            viewer_id=getattr(user, "pk", None),
        )
        page = Paginator(queryset, PAGE_SIZE).get_page(self.request.GET.get("page"))
        context["form"] = form
        context["filtered"] = filters.active
        context["total"] = page.paginator.count
        context["page_obj"] = page
        context["entries"] = [build_entry(user, c) for c in page]
        context["sort"] = sort.value
        context["sorts"] = (
            (GallerySort.NEWEST.value, "Newest"),
            (GallerySort.MOST_FORKED.value, "Most forked"),
        )
        return context
