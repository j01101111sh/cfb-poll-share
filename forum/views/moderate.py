"""Staff actions on threads and posts (POST only)."""

import logging
from typing import cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from accounts.models import User
from forum.models import Post, Thread
from forum.services import moderation

logger = logging.getLogger(__name__)

THREAD_ACTIONS = ("lock", "unlock", "hide", "unhide", "delete")
POST_ACTIONS = ("hide", "unhide", "delete")
_PAST = {
    "lock": "locked",
    "unlock": "unlocked",
    "hide": "hidden",
    "unhide": "restored",
}


class ThreadModerateView(LoginRequiredMixin, View):
    """Lock, hide or delete a thread. The service rejects non-staff with 403."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str, action: str) -> HttpResponse:
        """Apply ``action`` to the thread and go back to it (or its category)."""
        if action not in THREAD_ACTIONS:
            raise Http404
        actor = cast(User, request.user)
        thread = get_object_or_404(Thread.objects.select_related("category"), slug=slug)
        if action == "delete":
            moderation.delete_thread(actor, thread)
            messages.success(request, "Thread deleted.")
            return HttpResponseRedirect(
                reverse("forum:category", args=[thread.category.slug])
            )
        if action in ("lock", "unlock"):
            moderation.set_thread_locked(actor, thread, locked=action == "lock")
        else:
            moderation.set_thread_hidden(actor, thread, hidden=action == "hide")
        messages.success(request, f"Thread {_PAST[action]}.")
        return HttpResponseRedirect(reverse("forum:thread", args=[thread.slug]))


class PostModerateView(LoginRequiredMixin, View):
    """Hide, restore or delete a post. The service rejects non-staff with 403."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, pk: int, action: str) -> HttpResponse:
        """Apply ``action`` to the post and go back to its thread."""
        if action not in POST_ACTIONS:
            raise Http404
        actor = cast(User, request.user)
        post = get_object_or_404(Post.objects.select_related("thread"), pk=pk)
        thread_url = reverse("forum:thread", args=[post.thread.slug])
        if action == "delete":
            try:
                moderation.delete_post(actor, post)
            except moderation.CannotDeleteOpeningPostError:
                messages.error(
                    request, "That is the opening post. Delete the thread instead."
                )
                return HttpResponseRedirect(thread_url)
            messages.success(request, "Post deleted.")
        else:
            moderation.set_post_hidden(actor, post, hidden=action == "hide")
            messages.success(
                request, "Post hidden." if action == "hide" else "Post restored."
            )
        return HttpResponseRedirect(thread_url)
