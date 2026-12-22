"""Fork a locked model into its next version."""

import logging
from typing import cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from accounts.models import User
from predictions.forms.fork import ForkForm
from predictions.models import PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.fork import fork_model

logger = logging.getLogger(__name__)


class ForkModelView(LoginRequiredMixin, View):
    """On POST, create version ``n + 1`` of the model and open it.

    Only the owner may fork (403 for anyone else, staff included). A model that
    has not locked yet is edited, not forked, so it answers with an error message.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Fork ``slug`` with the submitted home-field advantage."""
        model = get_object_or_404(PredictiveModel, slug=slug)
        require_model_edit(request.user, model)
        back = HttpResponseRedirect(
            reverse("predictions:model", args=[model.slug]) + "?tab=versions"
        )
        form = ForkForm(request.POST)
        if not form.is_valid():
            messages.error(
                request, " ".join(str(m) for e in form.errors.values() for m in e)
            )
            return back
        try:
            fork = fork_model(
                cast(User, request.user),
                model,
                hfa_points=form.cleaned_data["hfa_points"],
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return back
        messages.success(
            request,
            f"Made {fork.slug}. It tracks games that kick off from now on.",
        )
        return HttpResponseRedirect(reverse("predictions:model", args=[fork.slug]))
