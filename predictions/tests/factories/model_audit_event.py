"""Factory for model audit events."""

import factory
from factory.django import DjangoModelFactory

from predictions.models import AuditEventKind, ModelAuditEvent
from predictions.tests.factories.predictive_model import PredictiveModelFactory


class ModelAuditEventFactory(DjangoModelFactory[ModelAuditEvent]):
    """Build a ``locked`` event for a new model."""

    class Meta:
        """Factory options."""

        model = ModelAuditEvent

    model = factory.SubFactory(PredictiveModelFactory)
    kind = AuditEventKind.LOCKED
