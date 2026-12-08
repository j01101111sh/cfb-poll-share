"""Factory for team ratings."""

import factory
from factory.django import DjangoModelFactory

from stats.models import RatingSystem, SeasonType, TeamRating
from stats.tests.factories.season import SeasonFactory
from stats.tests.factories.team_season import TeamSeasonFactory


class TeamRatingFactory(DjangoModelFactory[TeamRating]):
    """Build a week 1 SP+ rating for a team in the season."""

    class Meta:
        """Factory options."""

        model = TeamRating

    season = factory.SubFactory(SeasonFactory)
    season_type = SeasonType.REGULAR
    week = 1
    system = RatingSystem.SP
    team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..season")
    )
    value = 10.0
