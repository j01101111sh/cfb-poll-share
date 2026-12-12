"""Factory for model comments."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from predictions.models import ModelComment, ModelCommentReport
from predictions.tests.factories.predictive_model import PredictiveModelFactory


class ModelCommentFactory(DjangoModelFactory[ModelComment]):
    """Build a visible top-level comment by a new user on a new model."""

    class Meta:
        """Factory options."""

        model = ModelComment

    model = factory.SubFactory(PredictiveModelFactory)
    author = factory.SubFactory(UserFactory)
    body = factory.Sequence(lambda n: f"Comment {n}")


class ModelCommentReportFactory(DjangoModelFactory[ModelCommentReport]):
    """Build a report of a new comment by a new user."""

    class Meta:
        """Factory options."""

        model = ModelCommentReport

    comment = factory.SubFactory(ModelCommentFactory)
    reporter = factory.SubFactory(UserFactory)
