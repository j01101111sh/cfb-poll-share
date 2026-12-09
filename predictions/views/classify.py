"""The "Make predictive model" form: name, home-field advantage and a preview."""

import logging
from typing import Any, cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from predictions.forms.classify import ClassifyForm
from predictions.models import PredictiveModel
from predictions.services.classify import make_predictive, snapshot_config
from predictions.services.margin import DEFAULT_HFA
from predictions.services.preview import preview_picks
from rankings.models import RankingConfig
from rankings.services.access import require_edit

logger = logging.getLogger(__name__)


class ClassifyRankingView(LoginRequiredMixin, View):
    """Ask for a name and home-field advantage, then make version 1.

    Only the ranking's owner may open or submit the form; anyone else gets 403
    and an unknown slug 404. Permission is checked again in ``make_predictive``.
    The page shows ``k`` and a preview of next week's games, labelled as not
    locked: nothing is stored and the model is not locked until its first pick.
    """

    http_method_names = ["get", "post"]  # noqa: RUF012  # Django declares this as a plain list
    template_name = "predictions/classify.html"

    def _ranking(self, request: HttpRequest, slug: str) -> RankingConfig:
        """Return the ranking, or raise 404 or 403 if it is missing or not theirs."""
        ranking = get_object_or_404(RankingConfig, slug=slug)
        require_edit(request.user, ranking)
        if ranking.is_manual:
            # Hand-ordered rankings have no formula to classify (docs/manual-rankings.md).
            raise Http404
        return ranking

    def _render(
        self, request: HttpRequest, ranking: RankingConfig, form: ClassifyForm
    ) -> HttpResponse:
        """Render the form with a preview made with the form's HFA (or the default)."""
        hfa = form["hfa_points"].value()
        try:
            hfa_points = float(hfa) if hfa not in (None, "") else DEFAULT_HFA
        except TypeError, ValueError:
            hfa_points = DEFAULT_HFA
        draft = PredictiveModel(
            name=ranking.title,
            hfa_points=hfa_points,
            config_snapshot=snapshot_config(ranking),
        )
        preview = preview_picks(draft)
        context: dict[str, Any] = {
            "ranking": ranking,
            "form": form,
            "preview": preview,
            "has_stats": bool(
                draft.config_snapshot["components"]
                or draft.config_snapshot.get("rules")
                or draft.config_snapshot.get("stages")
                or draft.config_snapshot.get("formula")
            ),
        }
        return render(request, self.template_name, context)

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Show the form with the ranking's title and the default HFA."""
        ranking = self._ranking(request, slug)
        form = ClassifyForm(initial={"name": ranking.title, "hfa_points": DEFAULT_HFA})
        return self._render(request, ranking, form)

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Make the model and open its page, or show the form's errors."""
        ranking = self._ranking(request, slug)
        form = ClassifyForm(request.POST)
        if form.is_valid():
            try:
                model = make_predictive(
                    cast(User, request.user),
                    ranking,
                    name=form.cleaned_data["name"],
                    hfa_points=form.cleaned_data["hfa_points"],
                )
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(
                    request,
                    "Made predictive model "
                    f"{model.slug}. It tracks games that kick off from now on.",
                )
                return HttpResponseRedirect(
                    reverse("predictions:model", args=[model.slug])
                )
        return self._render(request, ranking, form)
