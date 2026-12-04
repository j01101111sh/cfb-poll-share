"""Factory for data quality findings."""

import factory
from factory.django import DjangoModelFactory

from stats.models import DataQualityFinding
from stats.tests.factories.sync_run import SyncRunFactory


class DataQualityFindingFactory(DjangoModelFactory[DataQualityFinding]):
    """Build a completed-without-score finding on a new run."""

    class Meta:
        """Factory options."""

        model = DataQualityFinding

    sync_run = factory.SubFactory(SyncRunFactory)
    kind = DataQualityFinding.Check.COMPLETED_WITHOUT_SCORE
    subject = factory.Sequence(lambda n: f"Game {n}")
    message = "Completed but has no final score."
