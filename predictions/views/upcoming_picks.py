"""A model's upcoming picks page."""

from typing import Any, override

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from core.services import runtime_settings
from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.upcoming_picks import upcoming_picks


class UpcomingPicksView(LoginRequiredMixin, TemplateView):
    """Show what a model has locked and when the rest will lock.

    Anyone who may open the model may read this page. Times are shown in the
    viewer's own time zone (``UserTimeZoneMiddleware``).
    """

    template_name = "predictions/upcoming_picks.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the model and its upcoming rows."""
        context = super().get_context_data(**kwargs)
        try:
            model = PredictiveModel.objects.get(slug=self.kwargs["slug"])
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_view(self.request.user, model)
        context.update(
            model=model,
            upcoming=upcoming_picks(model),
            lock_lead_minutes=runtime_settings.get_int("LOCK_LEAD_MINUTES"),
        )
        return context
