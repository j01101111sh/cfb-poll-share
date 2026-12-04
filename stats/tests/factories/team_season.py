"""Factory for team seasons."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Classification, TeamSeason
from stats.tests.factories.conference import ConferenceFactory
from stats.tests.factories.season import SeasonFactory
from stats.tests.factories.team import TeamFactory


class TeamSeasonFactory(DjangoModelFactory[TeamSeason]):
    """Build an FBS team season in a new conference."""

    class Meta:
        """Factory options."""

        model = TeamSeason

    team = factory.SubFactory(TeamFactory)
    season = factory.SubFactory(SeasonFactory)
    conference = factory.SubFactory(ConferenceFactory)
    classification = Classification.FBS
