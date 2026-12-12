"""Factory for ballots."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from rankings.models import Ballot
from rankings.tests.factories.ranking_config import RankingConfigFactory
from stats.tests.factories import SeasonFactory


class BallotFactory(DjangoModelFactory[Ballot]):
    """Build a ballot whose ranking belongs to the voter and the season."""

    class Meta:
        """Factory options."""

        model = Ballot

    voter = factory.SubFactory(UserFactory)
    season = factory.SubFactory(SeasonFactory)
    ranking = factory.SubFactory(
        RankingConfigFactory,
        owner=factory.SelfAttribute("..voter"),
        season=factory.SelfAttribute("..season"),
    )
