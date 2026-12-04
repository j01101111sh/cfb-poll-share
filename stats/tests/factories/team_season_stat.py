"""Factory for team season stat values."""

import factory
from factory.django import DjangoModelFactory

from stats.models import TeamSeasonStat
from stats.tests.factories.stat_definition import StatDefinitionFactory
from stats.tests.factories.team_season import TeamSeasonFactory


class TeamSeasonStatFactory(DjangoModelFactory[TeamSeasonStat]):
    """Build a stat value for a new team season and a new team stat."""

    class Meta:
        """Factory options."""

        model = TeamSeasonStat

    team_season = factory.SubFactory(TeamSeasonFactory)
    stat_definition = factory.SubFactory(StatDefinitionFactory)
    value = 1.0
