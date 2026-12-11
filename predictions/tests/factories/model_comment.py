"""Factory for model comments."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from predictions.models import ModelComment
from predictions.tests.factories.predictive_model import PredictiveModelFactory


class ModelCommentFactory(DjangoModelFactory[ModelComment]):
    """Build a visible top-level comment by a new user on a new model."""

    class Meta:
        """Factory options."""

        model = ModelComment

    model = factory.SubFactory(PredictiveModelFactory)
    author = factory.SubFactory(UserFactory)
    body = factory.Sequence(lambda n: f"Comment {n}")
