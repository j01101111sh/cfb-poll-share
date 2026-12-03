"""Factory for setup tokens."""

import factory
from factory.django import DjangoModelFactory

from accounts.models import SetupToken


class SetupTokenFactory(DjangoModelFactory[SetupToken]):
    """Build a setup token with a unique, known value."""

    class Meta:
        """Factory options."""

        model = SetupToken

    token = factory.Sequence(lambda n: f"test-setup-token-{n}")
