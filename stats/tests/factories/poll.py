"""Factory for polls."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Poll, PollType, SeasonType
from stats.tests.factories.season import SeasonFactory


class PollFactory(DjangoModelFactory[Poll]):
    """Build a week 1 AP poll with no entries."""

    class Meta:
        """Factory options."""

        model = Poll

    season = factory.SubFactory(SeasonFactory)
    season_type = SeasonType.REGULAR
    week = 1
    poll_type = PollType.AP
