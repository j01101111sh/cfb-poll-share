"""Factory for forum posts."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from forum.models import Post
from forum.tests.factories.thread import ThreadFactory


class PostFactory(DjangoModelFactory[Post]):
    """Build a post in a new thread."""

    class Meta:
        """Factory options."""

        model = Post

    thread = factory.SubFactory(ThreadFactory)
    author = factory.SubFactory(UserFactory)
    body = factory.Sequence(lambda n: f"Post body {n}")
