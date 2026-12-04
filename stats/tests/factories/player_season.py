"""Factory for player seasons."""

import factory
from factory.django import DjangoModelFactory

from stats.models import PlayerSeason
from stats.tests.factories.player import PlayerFactory
from stats.tests.factories.team_season import TeamSeasonFactory


class PlayerSeasonFactory(DjangoModelFactory[PlayerSeason]):
    """Build a quarterback on a new team season; the season follows the team."""

    class Meta:
        """Factory options."""

        model = PlayerSeason

    player = factory.SubFactory(PlayerFactory)
    team_season = factory.SubFactory(TeamSeasonFactory)
    season = factory.SelfAttribute("team_season.season")
    position = "QB"
    jersey = 7
    class_year = 2
