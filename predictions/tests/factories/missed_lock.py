"""Factory for missed locks."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from predictions.models import MissedLock
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.tests.factories import GameFactory


class MissedLockFactory(DjangoModelFactory[MissedLock]):
    """Build a missed lock for a new model and game."""

    class Meta:
        """Factory options."""

        model = MissedLock

    model = factory.SubFactory(PredictiveModelFactory)
    game = factory.SubFactory(GameFactory)
    deadline = datetime(2031, 9, 6, 19, 30, tzinfo=UTC)
