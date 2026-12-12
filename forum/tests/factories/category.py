"""Factory for forum categories."""

import factory
from factory.django import DjangoModelFactory

from forum.models import Category


class CategoryFactory(DjangoModelFactory[Category]):
    """Build a category with a unique name and slug."""

    class Meta:
        """Factory options."""

        model = Category

    name = factory.Sequence(lambda n: f"Category {n}")
    slug = factory.Sequence(lambda n: f"category-{n}")
