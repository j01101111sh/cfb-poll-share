"""Factory for player game stat values."""

import factory
from factory.django import DjangoModelFactory

from stats.models import PlayerGameStat
from stats.tests.factories.game import GameFactory
from stats.tests.factories.player_season import PlayerSeasonFactory
from stats.tests.factories.stat_definition import StatDefinitionFactory


class PlayerGameStatFactory(DjangoModelFactory[PlayerGameStat]):
    """Build a stat value for a player on the home side of a new game."""

    class Meta:
        """Factory options."""

        model = PlayerGameStat

    game = factory.SubFactory(GameFactory)
    player_season = factory.SubFactory(
        PlayerSeasonFactory,
        team_season=factory.SelfAttribute("..game.home_team_season"),
    )
    stat_definition = factory.SubFactory(StatDefinitionFactory)
    value = 1.0
