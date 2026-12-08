"""Factory for graded-score ledger rows."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from predictions.models import GradedScore
from stats.tests.factories import GameFactory


class GradedScoreFactory(DjangoModelFactory[GradedScore]):
    """Build a ledger row for a new game."""

    class Meta:
        """Factory options."""

        model = GradedScore

    game = factory.SubFactory(GameFactory)
    score_hash = "0" * 64
    graded_at = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
