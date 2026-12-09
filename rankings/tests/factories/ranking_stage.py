"""Factories for the stages of a multi-step ranking and their terms."""

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from rankings.models import Mode, RankingStage, StageTerm
from rankings.tests.factories.ranking_config import RankingConfigFactory
from stats.tests.factories import StatDefinitionFactory


class RankingStageFactory(DjangoModelFactory[RankingStage]):
    """Build a stage on a new multi-step ranking."""

    class Meta:
        """Factory options."""

        model = RankingStage

    config = factory.SubFactory(RankingConfigFactory, mode=Mode.STAGED)
    position = factory.Sequence(lambda n: n)
    name = factory.Sequence(lambda n: f"Stage {n}")


class StageTermFactory(DjangoModelFactory[StageTerm]):
    """Build a weight-1 term on a new stage, reading a new team stat."""

    class Meta:
        """Factory options."""

        model = StageTerm

    stage = factory.SubFactory(RankingStageFactory)
    position = factory.Sequence(lambda n: n)
    stat = factory.SubFactory(StatDefinitionFactory)
    weight = Decimal(1)
