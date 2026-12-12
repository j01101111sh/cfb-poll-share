"""A thread and its posts, with the reply form."""

import logging
from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from forum.forms.reply import ReplyForm
from forum.models import Thread
from forum.services import access, editing
from forum.services.posting import PostingNotAllowedError, create_reply
from forum.services.queries import thread_posts
from rankings.services import access as ranking_access

logger = logging.getLogger(__name__)

PAGE_SIZE = 25

# Moderation buttons shown to staff: the action in the URL and its label.


def _thread_actions(thread: Thread) -> list[tuple[str, str]]:
    """Return the moderation buttons that make sense for ``thread`` right now."""
    return [
        ("unlock", "Unlock") if thread.is_locked else ("lock", "Lock"),
        ("unhide", "Restore thread") if thread.is_hidden else ("hide", "Hide thread"),
        ("delete", "Delete thread"),
    ]


class ThreadDetailView(LoginRequiredMixin, View):
    """Show a thread; POST adds a reply."""

    def _thread(self, request: HttpRequest, slug: str) -> Thread:
        """Return the thread, or 404 when it is missing or hidden from the member."""
        thread = get_object_or_404(
            Thread.objects.select_related(
                "category",
                "author",
                "ranking",
                "team",
                "game__home_team_season__team",
                "game__away_team_season__team",
            ),
            slug=slug,
        )
        if not access.can_view_thread(request.user, thread):
            raise Http404
        return thread

    def _render(
        self,
        request: HttpRequest,
        thread: Thread,
        form: ReplyForm,
        *,
        status: int = 200,
    ) -> HttpResponse:
        """Render the thread page."""
        page = Paginator(thread_posts(thread), PAGE_SIZE).get_page(
            request.GET.get("page")
        )
        ranking = thread.ranking
        if ranking is not None and not ranking_access.can_view(request.user, ranking):
            ranking = None
        first_id = (
            thread.posts.order_by("created_at", "id")
            .values_list("pk", flat=True)
            .first()
        )
        editable = [
            post.pk
            for post in page
            if editing.edit_block_reason(request.user, post) is None
        ]
        return render(
            request,
            "forum/thread.html",
            {
                "thread": thread,
                "page_obj": page,
                "form": form,
                "first_post_id": first_id,
                "editable_post_ids": editable,
                "linked_ranking": ranking,
                "block_reason": access.posting_block_reason(request.user, thread),
                "is_moderator": access.is_moderator(request.user),
                "thread_actions": _thread_actions(thread),
            },
            status=status,
        )

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Show one page of the thread."""
        return self._render(request, self._thread(request, slug), ReplyForm())

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Add a reply and jump to it."""
        thread = self._thread(request, slug)
        form = ReplyForm(request.POST)
        if not form.is_valid():
            return self._render(request, thread, form, status=400)
        try:
            post = create_reply(
                cast(User, request.user), thread, body=form.cleaned_data["body"]
            )
        except PostingNotAllowedError as error:
            form.add_error(None, str(error))
            return self._render(request, thread, form, status=403)
        last = Paginator(thread_posts(thread), PAGE_SIZE).num_pages
        url = (
            f"{reverse('forum:thread', args=[thread.slug])}?page={last}#post-{post.pk}"
        )
        return HttpResponseRedirect(url)
