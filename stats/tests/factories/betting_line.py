"""Factory for betting lines."""

from datetime import UTC, datetime
from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from stats.models import BettingLine
from stats.tests.factories.game import GameFactory


class BettingLineFactory(DjangoModelFactory[BettingLine]):
    """Build a line with the home team a 7-point favorite."""

    class Meta:
        """Factory options."""

        model = BettingLine

    game = factory.SubFactory(GameFactory)
    provider = "consensus"
    fetched_at = datetime(2025, 8, 28, 12, 0, tzinfo=UTC)
    spread = Decimal("-7.0")
    spread_open = Decimal("-6.5")
    total = Decimal("55.5")
    total_open = Decimal("54.5")
