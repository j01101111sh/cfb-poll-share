"""Factory for saved leaderboard views."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from stats.models import SavedLeaderboardView


class SavedLeaderboardViewFactory(DjangoModelFactory[SavedLeaderboardView]):
    """Build a team-board efficiency view for a new user."""

    class Meta:
        """Factory options."""

        model = SavedLeaderboardView

    user = factory.SubFactory(UserFactory)
    name = factory.Sequence(lambda n: f"View {n}")
    board = "team"
    category = "efficiency"
    filters = factory.LazyFunction(dict)
    columns = factory.LazyFunction(lambda: ["team.off_ppa"])
