"""The threads of one category."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from forum.models import Category
from forum.services import access
from forum.services.queries import category_threads

PAGE_SIZE = 20


class CategoryView(LoginRequiredMixin, TemplateView):
    """List a category's threads, most recently active first."""

    template_name = "forum/category.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the category and the requested page of threads."""
        context = super().get_context_data(**kwargs)
        category = get_object_or_404(Category, slug=self.kwargs["slug"])
        if not access.can_view_category(self.request.user, category):
            raise Http404
        paginator = Paginator(category_threads(self.request.user, category), PAGE_SIZE)
        context["category"] = category
        context["post_block_reason"] = access.category_block_reason(
            self.request.user, category
        )
        context["page_obj"] = paginator.get_page(self.request.GET.get("page"))
        return context
