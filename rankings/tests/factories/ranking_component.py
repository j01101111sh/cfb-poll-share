"""Factory for ranking components."""

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from rankings.models import RankingComponent
from rankings.tests.factories.ranking_config import RankingConfigFactory
from stats.tests.factories import StatDefinitionFactory


class RankingComponentFactory(DjangoModelFactory[RankingComponent]):
    """Build a weight-1 component on a new config and a new team stat."""

    class Meta:
        """Factory options."""

        model = RankingComponent

    config = factory.SubFactory(RankingConfigFactory)
    stat = factory.SubFactory(StatDefinitionFactory)
    weight = Decimal(1)
