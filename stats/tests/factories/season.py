"""Factory for seasons."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Season


class SeasonFactory(DjangoModelFactory[Season]):
    """Build a season with a distinct year."""

    class Meta:
        """Factory options."""

        model = Season
        django_get_or_create = ("year",)

    year = factory.Sequence(lambda n: 2000 + n)
