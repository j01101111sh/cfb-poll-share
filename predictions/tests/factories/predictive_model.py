"""Factory for predictive models."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from predictions.models import PredictiveModel
from predictions.services.classify import hash_snapshot

_SNAPSHOT = {"v": 1, "normalization": "zscore", "components": []}


class PredictiveModelFactory(DjangoModelFactory[PredictiveModel]):
    """Build a version 1 link-only model with an empty recipe snapshot."""

    class Meta:
        """Factory options."""

        model = PredictiveModel

    owner = factory.SubFactory(UserFactory)
    name = factory.Sequence(lambda n: f"Model {n}")
    base_slug = factory.Sequence(lambda n: f"model-{n}")
    version = 1
    slug = factory.LazyAttribute(lambda o: f"{o.base_slug}-v{o.version}")
    config_snapshot = factory.LazyFunction(lambda: dict(_SNAPSHOT))
    config_hash = factory.LazyFunction(lambda: hash_snapshot(_SNAPSHOT))
