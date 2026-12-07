"""Factory for hand-ordered ranking entries."""

import factory
from factory.django import DjangoModelFactory

from rankings.models import ManualRankingEntry, Mode
from rankings.tests.factories.ranking_config import RankingConfigFactory
from stats.tests.factories import TeamFactory


class ManualRankingEntryFactory(DjangoModelFactory[ManualRankingEntry]):
    """Build the first-place entry of a new hand-ordered week 1 ranking."""

    class Meta:
        """Factory options."""

        model = ManualRankingEntry

    config = factory.SubFactory(RankingConfigFactory, mode=Mode.MANUAL, week=1)
    team = factory.SubFactory(TeamFactory)
    position = 1
