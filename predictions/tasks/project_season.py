"""Task that recomputes a model's rest-of-season projection."""

import logging

from django.tasks import task

from predictions.models import PredictiveModel
from predictions.services.season_projection import compute_projection

logger = logging.getLogger(__name__)


@task(queue_name="default")
def project_season(model_id: int, season: int) -> None:
    """Simulate ``season`` for the model and store the result (JSON arguments only)."""
    try:
        model = PredictiveModel.objects.get(pk=model_id)
    except PredictiveModel.DoesNotExist:
        logger.warning("Projection skipped: model %s no longer exists", model_id)
        return
    compute_projection(model, season)
