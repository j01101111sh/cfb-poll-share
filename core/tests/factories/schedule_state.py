"""Factory for recurring job schedule state."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from core.models import ScheduleState


class ScheduleStateFactory(DjangoModelFactory[ScheduleState]):
    """Build the stored state of a five-minute recurring job that has not run yet."""

    class Meta:
        """Factory options."""

        model = ScheduleState

    name = factory.Sequence(lambda n: f"test.job{n}")
    spec = "every 300s"
    next_run_at = datetime(2026, 12, 3, 6, 20, tzinfo=UTC)
