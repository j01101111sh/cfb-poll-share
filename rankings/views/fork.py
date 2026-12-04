"""Fork a ranking into one the member owns."""

import logging
from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.models import RankingConfig
from rankings.services.forking import fork_ranking

logger = logging.getLogger(__name__)


class RankingForkView(LoginRequiredMixin, View):
    """On POST, copy the ranking and open the new copy.

    Permission is checked in ``fork_ranking``; a ranking the member cannot open
    answers 403.
    """

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Fork ``slug`` for the signed-in member and redirect to the copy."""
        source = get_object_or_404(RankingConfig, slug=slug)
        # Hidden rankings answer 403 from the service; unknown slugs 404 above.
        fork = fork_ranking(cast(User, request.user), source)
        return HttpResponseRedirect(reverse("rankings:detail", args=[fork.slug]))
