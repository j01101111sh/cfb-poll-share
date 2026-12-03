"""Factory for the CFBD quota state."""

import factory
from factory.django import DjangoModelFactory

from stats.models import CfbdQuotaState


class CfbdQuotaStateFactory(DjangoModelFactory[CfbdQuotaState]):
    """Build a quota state row; the table holds one, so rows get distinct ids."""

    class Meta:
        """Factory options."""

        model = CfbdQuotaState

    id = factory.Sequence(lambda n: n + 100)
    exhausted_until = None
