"""Lock a predictive model when its first pick is made."""

import logging

from django.utils import timezone

from predictions.models import AuditEventKind, PredictiveModel
from predictions.services.audit import record_event

logger = logging.getLogger(__name__)


def lock_model(model: PredictiveModel) -> bool:
    """Set ``first_locked_at`` if it is not set yet; return whether this call did.

    Pick generation calls this just before it writes a model's first pick. It
    is one conditional ``UPDATE``, so concurrent callers lock exactly once and
    the first timestamp is never overwritten (the database trigger would
    refuse it anyway).
    """
    now = timezone.now()
    changed = PredictiveModel.objects.filter(
        pk=model.pk, first_locked_at__isnull=True
    ).update(first_locked_at=now)
    if changed:
        model.first_locked_at = now
        record_event(model, AuditEventKind.LOCKED, occurred_at=now)
        logger.info("Predictive model %s locked", model.pk)
    else:
        model.refresh_from_db(fields=["first_locked_at"])
    return bool(changed)
