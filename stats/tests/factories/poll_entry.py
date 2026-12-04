"""Factory for poll entries."""

import factory
from factory.django import DjangoModelFactory

from stats.models import PollEntry
from stats.tests.factories.poll import PollFactory
from stats.tests.factories.team_season import TeamSeasonFactory


class PollEntryFactory(DjangoModelFactory[PollEntry]):
    """Build a first-place entry for a team in the poll's season."""

    class Meta:
        """Factory options."""

        model = PollEntry

    poll = factory.SubFactory(PollFactory)
    team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..poll.season")
    )
    rank = 1
    points = 1500
    first_place_votes = 10
