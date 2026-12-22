"""Hide, unhide, delete or report a comment on a model."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.models import ModelComment
from predictions.services import comments

ACTIONS = ("hide", "unhide", "delete", "report")


class ModerateCommentView(LoginRequiredMixin, View):
    """On POST, apply ``action`` to one comment.

    Hide, unhide and delete are for the model's owner and staff (403 for
    anyone else). Any member who can open the model may report.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(
        self, request: HttpRequest, slug: str, comment_id: int, action: str
    ) -> HttpResponse:
        """Run ``action`` on comment ``comment_id`` of the model ``slug``."""
        if action not in ACTIONS:
            raise Http404
        comment = get_object_or_404(
            ModelComment.objects.select_related("model"),
            pk=comment_id,
            model__slug=slug,
        )
        if action == "hide":
            comments.set_hidden(request.user, comment, True)
            messages.success(request, "Comment hidden.")
        elif action == "unhide":
            comments.set_hidden(request.user, comment, False)
            messages.success(request, "Comment shown again.")
        elif action == "delete":
            comments.delete_comment(request.user, comment)
            messages.success(request, "Comment deleted.")
        elif comments.report_comment(request.user, comment):
            messages.success(request, "Thanks, the owner and staff can now review it.")
        else:
            messages.info(request, "You already reported that comment.")
        return HttpResponseRedirect(
            reverse("predictions:model", args=[slug]) + "?tab=activity#comments"
        )
