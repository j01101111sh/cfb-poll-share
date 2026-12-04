"""Factory for player season stat values."""

import factory
from factory.django import DjangoModelFactory

from stats.models import PlayerSeasonStat, StatEntity
from stats.tests.factories.player_season import PlayerSeasonFactory
from stats.tests.factories.stat_definition import StatDefinitionFactory


class PlayerSeasonStatFactory(DjangoModelFactory[PlayerSeasonStat]):
    """Build a stat value for a new player season and a new player stat."""

    class Meta:
        """Factory options."""

        model = PlayerSeasonStat

    player_season = factory.SubFactory(PlayerSeasonFactory)
    stat_definition = factory.SubFactory(
        StatDefinitionFactory,
        entity=StatEntity.PLAYER,
        key=factory.Sequence(lambda n: f"player.test_stat_{n}"),
        source_endpoint="stats/player/season",
    )
    value = 1.0
