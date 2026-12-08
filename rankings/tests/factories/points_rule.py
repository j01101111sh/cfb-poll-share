"""Factory for game-points rules."""

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from rankings.models import PointsRule, RuleKind
from rankings.tests.factories.ranking_config import RankingConfigFactory


class PointsRuleFactory(DjangoModelFactory[PointsRule]):
    """Build a rule worth 3 points for winning, on a new game-points ranking."""

    class Meta:
        """Factory options."""

        model = PointsRule

    config = factory.SubFactory(RankingConfigFactory, mode="points")
    position = factory.Sequence(lambda n: n)
    kind = RuleKind.WIN
    points = Decimal(3)
