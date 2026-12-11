"""Factory for forum threads."""

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from forum.models import Thread
from forum.tests.factories.category import CategoryFactory


class ThreadFactory(DjangoModelFactory[Thread]):
    """Build a thread (without posts; use ``PostFactory`` for the opening post)."""

    class Meta:
        """Factory options."""

        model = Thread

    category = factory.SubFactory(CategoryFactory)
    author = factory.SubFactory(UserFactory)
    title = factory.Sequence(lambda n: f"Thread {n}")
    last_post_at = factory.LazyFunction(timezone.now)
