"""Turn comments on or off for a model."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from predictions.models import PredictiveModel
from predictions.services.comments import set_comments_enabled


class ToggleCommentsView(LoginRequiredMixin, View):
    """On POST, set comments on (``enabled=1``) or off for the owner's model."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Apply the owner's choice (403 for anyone else, staff included)."""
        model = get_object_or_404(PredictiveModel, slug=slug)
        enabled = request.POST.get("enabled") == "1"
        set_comments_enabled(request.user, model, enabled)
        messages.success(
            request, "Comments are on." if enabled else "Comments are off."
        )
        return HttpResponseRedirect(
            reverse("predictions:model", args=[slug]) + "?tab=activity#comments"
        )
