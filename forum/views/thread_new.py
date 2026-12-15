"""Start a thread."""

import logging
from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from forum.forms.thread import ThreadForm
from forum.models import Category
from forum.services import access
from forum.services.links import build_links
from forum.services.posting import PostingNotAllowedError, create_thread

logger = logging.getLogger(__name__)


class ThreadCreateView(LoginRequiredMixin, View):
    """Show the new-thread form and create the thread on POST.

    ``?team=<id>`` and ``?game=<id>`` (and ``?ranking=<link>``) prefill what the
    thread is about, so "Discuss" links on other pages can start one.
    """

    def _category(self, request: HttpRequest, slug: str) -> Category:
        """Return the category, or 404 when this member cannot open it."""
        category = get_object_or_404(Category, slug=slug)
        if not access.can_view_category(request.user, category):
            raise Http404
        return category

    def _render(
        self,
        request: HttpRequest,
        category: Category,
        form: ThreadForm,
        *,
        status: int = 200,
    ) -> HttpResponse:
        """Render the form page for ``category``."""
        return render(
            request,
            "forum/thread_new.html",
            {
                "category": category,
                "form": form,
                "block_reason": access.posting_block_reason(
                    request.user, category=category
                ),
            },
            status=status,
        )

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Show an empty form, prefilled from the query string."""
        category = self._category(request, slug)
        initial = {key: request.GET.get(key, "") for key in ("ranking", "team", "game")}
        return self._render(request, category, ThreadForm(initial=initial))

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Create the thread, or show what is wrong."""
        category = self._category(request, slug)
        user = cast(User, request.user)
        form = ThreadForm(request.POST)
        if not form.is_valid():
            return self._render(request, category, form, status=400)
        data = form.cleaned_data
        try:
            links = build_links(
                user,
                ranking=data["ranking"],
                team_id=data["team"],
                game_id=data["game"],
            )
        except ValidationError as error:
            form.add_error("ranking", error)
            return self._render(request, category, form, status=400)
        try:
            thread = create_thread(
                user, category, title=data["title"], body=data["body"], links=links
            )
        except PostingNotAllowedError as error:
            form.add_error(None, str(error))
            return self._render(request, category, form, status=403)
        return HttpResponseRedirect(reverse("forum:thread", args=[thread.slug]))
