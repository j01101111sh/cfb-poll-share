"""A model's rest-of-season projection page and its refresh button."""

import logging
from typing import Any, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views import View
from django.views.generic import TemplateView

from predictions.models import PredictiveModel
from predictions.services.access import (
    can_edit_model,
    require_model_edit,
    require_model_view,
)
from predictions.services.season_projection import read_projection
from predictions.tasks.project_season import project_season
from stats.models import Season
from stats.services.season import current_season

logger = logging.getLogger(__name__)


def _get_model(slug: str) -> PredictiveModel:
    """Return the model for ``slug`` or raise 404."""
    try:
        return PredictiveModel.objects.get(slug=slug)
    except PredictiveModel.DoesNotExist:
        raise Http404 from None


class ProjectionView(LoginRequiredMixin, TemplateView):
    """Show the cached projection. A page request never runs the simulation."""

    template_name = "predictions/projection.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the model and the stored projection, if any."""
        context = super().get_context_data(**kwargs)
        model = _get_model(self.kwargs["slug"])
        require_model_view(self.request.user, model)
        season = current_season()
        context.update(
            model=model,
            season=season,
            view=read_projection(model, season),
            is_owner=can_edit_model(self.request.user, model),
            season_synced=Season.objects.filter(pk=season).exists(),
        )
        return context


class RefreshProjectionView(LoginRequiredMixin, View):
    """Queue a fresh simulation. Only the model's owner may ask."""

    def post(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Enqueue the task and go back to the page."""
        model = _get_model(str(kwargs["slug"]))
        require_model_edit(request.user, model)
        season = current_season()
        # The task needs a Season row; say so now rather than failing in the worker.
        if not Season.objects.filter(pk=season).exists():
            messages.error(
                request,
                f"Nothing to project: no {season} season data has been synced yet.",
            )
            return redirect("predictions:projection", slug=model.slug)
        project_season.enqueue(model_id=model.pk, season=season)
        messages.info(request, "Projection queued. Reload in a moment.")
        return redirect("predictions:projection", slug=model.slug)
