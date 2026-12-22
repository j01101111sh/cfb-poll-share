"""Post a comment or reply on a model's page."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.comments import post_comment


class PostCommentView(LoginRequiredMixin, View):
    """On POST, add a comment (optionally a reply) and return to the model page."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Post ``body`` (and ``parent``, for a reply) on the model ``slug``."""
        model = get_object_or_404(PredictiveModel, slug=slug)
        require_model_view(request.user, model)
        parent = request.POST.get("parent", "")
        try:
            post_comment(
                request.user,
                model,
                request.POST.get("body", ""),
                int(parent) if parent.isdigit() else None,
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Comment posted.")
        return HttpResponseRedirect(
            reverse("predictions:model", args=[model.slug]) + "?tab=activity#comments"
        )
