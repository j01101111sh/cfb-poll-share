"""Factory for team game stat values."""

import factory
from factory.django import DjangoModelFactory

from stats.models import TeamGameStat
from stats.tests.factories.game import GameFactory
from stats.tests.factories.stat_definition import StatDefinitionFactory


class TeamGameStatFactory(DjangoModelFactory[TeamGameStat]):
    """Build a stat value for the home side of a new game."""

    class Meta:
        """Factory options."""

        model = TeamGameStat

    game = factory.SubFactory(GameFactory)
    team_season = factory.SelfAttribute("game.home_team_season")
    stat_definition = factory.SubFactory(StatDefinitionFactory)
    value = 1.0
