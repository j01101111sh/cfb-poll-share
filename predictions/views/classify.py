"""Make a predictive model from a ranking."""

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
from predictions.services.classify import make_predictive
from rankings.models import RankingConfig

logger = logging.getLogger(__name__)


class ClassifyRankingView(LoginRequiredMixin, View):
    """On POST, make version 1 of a predictive model from the ranking.

    Permission is checked in ``make_predictive``; a ranking the member cannot
    open answers 403 and an unknown slug 404. The model page and the full form
    arrive with E8-07 and E8-08, so for now the member lands back on the ranking.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Classify ``slug`` for the signed-in member and return to the ranking."""
        ranking = get_object_or_404(RankingConfig, slug=slug)
        try:
            model = make_predictive(cast(User, request.user), ranking)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(
                request,
                f"Made predictive model {model.slug}. It tracks games that kick off "
                "from now on.",
            )
        return HttpResponseRedirect(reverse("rankings:detail", args=[ranking.slug]))
