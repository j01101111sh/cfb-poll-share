"""Factory for lock sweep records."""

from datetime import UTC, datetime

from factory.django import DjangoModelFactory

from predictions.models import LockSweepRun


class LockSweepRunFactory(DjangoModelFactory[LockSweepRun]):
    """Build a clean sweep over one model that made one pick."""

    class Meta:
        """Factory options."""

        model = LockSweepRun

    started_at = datetime(2026, 12, 4, 11, 59, tzinfo=UTC)
    finished_at = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    models_swept = 1
    picks = 1
    no_picks = 0
    missed = 0
    failed_models = 0
