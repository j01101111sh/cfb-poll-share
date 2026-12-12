"""Factory for season projections."""

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from predictions.models import SeasonProjection
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.tests.factories import SeasonFactory


class SeasonProjectionFactory(DjangoModelFactory[SeasonProjection]):
    """Build an empty projection of 100 runs."""

    class Meta:
        """Factory options."""

        model = SeasonProjection

    model = factory.SubFactory(PredictiveModelFactory)
    season = factory.SubFactory(SeasonFactory)
    as_of = factory.LazyFunction(timezone.now)
    runs = 100
    seed = 502
    games_simulated = 0
    games_unmodeled = 0
