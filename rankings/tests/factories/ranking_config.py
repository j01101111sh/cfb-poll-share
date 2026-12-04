"""Factory for ranking configs."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from rankings.models import RankingConfig


class RankingConfigFactory(DjangoModelFactory[RankingConfig]):
    """Build a link-only FBS z-score ranking for the current season."""

    class Meta:
        """Factory options."""

        model = RankingConfig

    owner = factory.SubFactory(UserFactory)
    title = factory.Sequence(lambda n: f"Ranking {n}")
