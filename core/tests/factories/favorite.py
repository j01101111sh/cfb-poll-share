"""Factory for favorites."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from core.models import Favorite
from stats.tests.factories import TeamFactory


class FavoriteFactory(DjangoModelFactory[Favorite]):
    """Build a pin on a new team for a new member."""

    class Meta:
        """Factory options."""

        model = Favorite

    user = factory.SubFactory(UserFactory)
    team = factory.SubFactory(TeamFactory)
