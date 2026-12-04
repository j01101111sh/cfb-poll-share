"""Factory for kickoff changes."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from stats.models import KickoffChange
from stats.tests.factories.game import GameFactory


class KickoffChangeFactory(DjangoModelFactory[KickoffChange]):
    """Build a one-hour kickoff delay."""

    class Meta:
        """Factory options."""

        model = KickoffChange

    game = factory.SubFactory(GameFactory)
    changed_at = datetime(2025, 8, 29, 12, 0, tzinfo=UTC)
    previous_start_date = datetime(2025, 8, 30, 19, 30, tzinfo=UTC)
    new_start_date = datetime(2025, 8, 30, 20, 30, tzinfo=UTC)
    previous_start_time_tbd = False
    new_start_time_tbd = False
