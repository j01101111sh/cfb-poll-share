"""Factory for conferences."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Classification, Conference


class ConferenceFactory(DjangoModelFactory[Conference]):
    """Build an FBS conference."""

    class Meta:
        """Factory options."""

        model = Conference

    cfbd_id = factory.Sequence(lambda n: 9_000_000 + n)
    name = factory.Sequence(lambda n: f"Conference {n}")
    short_name = factory.Sequence(lambda n: f"Conf {n}")
    abbreviation = factory.Sequence(lambda n: f"C{n}")
    classification = Classification.FBS
