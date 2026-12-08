"""Factory for grade audit events."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import GradeAuditEvent
from stats.tests.factories import GameFactory


class GradeAuditEventFactory(DjangoModelFactory[GradeAuditEvent]):
    """Build a correction from 30-20 to 20-30 on a new game."""

    class Meta:
        """Factory options."""

        model = GradeAuditEvent

    game = factory.SubFactory(GameFactory)
    previous_score_hash = "a" * 64
    new_score_hash = "b" * 64
    previous_home_points = 30
    previous_away_points = 20
    new_home_points = 20
    new_away_points = 30
    results_regraded = 1
