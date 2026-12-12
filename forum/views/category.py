"""The threads of one category."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView

from forum.models import Category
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
        paginator = Paginator(category_threads(self.request.user, category), PAGE_SIZE)
        context["category"] = category
        context["page_obj"] = paginator.get_page(self.request.GET.get("page"))
        return context
