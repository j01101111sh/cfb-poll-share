"""Factory for weekly result summaries."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import ModelWeekSummary
from predictions.tests.factories.predictive_model import PredictiveModelFactory
from stats.models import SeasonType
from stats.tests.factories import SeasonFactory


class ModelWeekSummaryFactory(DjangoModelFactory[ModelWeekSummary]):
    """Build an empty summary for week 1 of the regular season."""

    class Meta:
        """Factory options."""

        model = ModelWeekSummary

    model = factory.SubFactory(PredictiveModelFactory)
    season = factory.SubFactory(SeasonFactory)
    season_type = SeasonType.REGULAR
    week = 1
