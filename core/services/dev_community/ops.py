"""Ops data so ``/ops/`` panels are not all empty (only what is cheap to make).

The missed lock comes from the model seed. This adds one lock sweep run, and
marks one of them as having failed a model, the way the sweep records it.
"""

import logging
from datetime import timedelta

from django.utils import timezone

from predictions.models import LockSweepRun

logger = logging.getLogger(__name__)


def seed_ops() -> None:
    """Record two lock sweep runs, one clean and one with a failed model."""
    if LockSweepRun.objects.exists():
        return
    now = timezone.now()
    for minutes_ago, picks, failed in ((90, 12, 1), (30, 8, 0)):
        finished = now - timedelta(minutes=minutes_ago)
        LockSweepRun.objects.create(
            started_at=finished - timedelta(seconds=4),
            finished_at=finished,
            models_swept=4,
            picks=picks,
            no_picks=0,
            missed=0,
            failed_models=failed,
        )
