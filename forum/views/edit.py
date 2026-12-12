"""Edit your own post, and staff view of a post's earlier versions."""

import logging
from typing import cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from forum.forms.edit import EditPostForm
from forum.models import Post
from forum.services import access, editing

logger = logging.getLogger(__name__)


def _post(request: HttpRequest, pk: int) -> Post:
    """Return the post, or 404 when the member cannot open its thread."""
    post = get_object_or_404(Post.objects.select_related("thread", "author"), pk=pk)
    if not access.can_view_thread(request.user, post.thread):
        raise Http404
    return post


class PostEditView(LoginRequiredMixin, View):
    """Show the edit form and save the change on POST."""

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show the form, or the reason the post cannot be edited."""
        post = _post(request, pk)
        reason = editing.edit_block_reason(request.user, post)
        form = EditPostForm(initial={"body": post.body})
        return render(
            request,
            "forum/edit.html",
            {"post": post, "form": form, "block_reason": reason},
            status=200 if reason is None else 403,
        )

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Save the new body and return to the post."""
        post = _post(request, pk)
        form = EditPostForm(request.POST)
        status = 400
        if form.is_valid():
            try:
                editing.edit_post(
                    cast(User, request.user), post, body=form.cleaned_data["body"]
                )
            except editing.EditNotAllowedError as error:
                form.add_error(None, str(error))
                status = 403
            else:
                messages.success(request, "Post updated.")
                return HttpResponseRedirect(
                    f"{reverse('forum:thread', args=[post.thread.slug])}#post-{post.pk}"
                )
        return render(
            request,
            "forum/edit.html",
            {"post": post, "form": form, "block_reason": None},
            status=status,
        )


class PostHistoryView(LoginRequiredMixin, View):
    """Staff only: the earlier versions of an edited post."""

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show the old versions; 403 for anyone but staff."""
        post = _post(request, pk)
        revisions = editing.post_history(request.user, post)
        return render(
            request, "forum/history.html", {"post": post, "revisions": revisions}
        )
