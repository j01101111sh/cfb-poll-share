"""Factory for games."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from stats.models import Game, SeasonType
from stats.tests.factories.season import SeasonFactory
from stats.tests.factories.team_season import TeamSeasonFactory


class GameFactory(DjangoModelFactory[Game]):
    """Build an unplayed regular-season game between two FBS teams."""

    class Meta:
        """Factory options."""

        model = Game

    cfbd_id = factory.Sequence(lambda n: 400_000_000 + n)
    season = factory.SubFactory(SeasonFactory)
    week = 1
    season_type = SeasonType.REGULAR
    start_date = datetime(2025, 8, 30, 19, 30, tzinfo=UTC)
    home_team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..season")
    )
    away_team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..season")
    )
