"""Factory for season result summaries."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import ModelSeasonSummary
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.tests.factories import SeasonFactory


class ModelSeasonSummaryFactory(DjangoModelFactory[ModelSeasonSummary]):
    """Build an empty season summary."""

    class Meta:
        """Factory options."""

        model = ModelSeasonSummary

    model = factory.SubFactory(PredictiveModelFactory)
    season = factory.SubFactory(SeasonFactory)
