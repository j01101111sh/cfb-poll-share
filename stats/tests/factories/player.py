"""Factory for players."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Player


class PlayerFactory(DjangoModelFactory[Player]):
    """Build a player with a unique CFBD id."""

    class Meta:
        """Factory options."""

        model = Player

    cfbd_id = factory.Sequence(lambda n: str(90_000_000 + n))
    name = factory.Sequence(lambda n: f"Player {n}")
