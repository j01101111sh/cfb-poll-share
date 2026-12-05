"""Factory for saved leaderboard column preferences."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from stats.models import LeaderboardColumnPreference


class LeaderboardColumnPreferenceFactory(
    DjangoModelFactory[LeaderboardColumnPreference]
):
    """Build a team-board efficiency default for a new user."""

    class Meta:
        """Factory options."""

        model = LeaderboardColumnPreference

    user = factory.SubFactory(UserFactory)
    board = "team"
    category = "efficiency"
    columns = factory.LazyFunction(lambda: ["team.off_ppa"])
