"""Factory for consensus ranking sources."""

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from rankings.models import ConsensusSource, Mode, SourceKind
from rankings.tests.factories.ranking_config import RankingConfigFactory
from stats.models import PollType


class ConsensusSourceFactory(DjangoModelFactory[ConsensusSource]):
    """Build a weight-1 AP poll source on a new hand-ordered week 1 ranking."""

    class Meta:
        """Factory options."""

        model = ConsensusSource

    config = factory.SubFactory(RankingConfigFactory, mode=Mode.MANUAL, week=1)
    kind = SourceKind.POLL
    poll_type = PollType.AP
    weight = Decimal(1)
