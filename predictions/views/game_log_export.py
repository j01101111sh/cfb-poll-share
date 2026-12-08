"""Download of a model's graded game log."""

from typing import override

from django.http import Http404, HttpRequest

from core.services.export_stream import ExportTable
from core.views.export import ExportView
from predictions.models import PredictiveModel
from predictions.services.access import require_model_view
from predictions.services.game_log_export import game_log_export


class GameLogExportView(ExportView):
    """Export a model's game log with the page's filters.

    Anyone who may open the model may export its log, as for the page.
    """

    @override
    def build_export(self, request: HttpRequest, **kwargs: object) -> ExportTable:
        """Return the model's log after checking the viewer may see the model."""
        try:
            model = PredictiveModel.objects.get(slug=kwargs["slug"])
        except PredictiveModel.DoesNotExist:
            raise Http404 from None
        require_model_view(request.user, model)
        return game_log_export(model, request.GET)
