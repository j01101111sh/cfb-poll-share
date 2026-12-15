"""Tests for the default categories."""

import pytest

from forum.models import Category
from forum.services.categories import DEFAULT_CATEGORIES, seed_categories

pytestmark = pytest.mark.django_db


def test_seed_creates_defaults_once() -> None:
    """Running the startup hook twice leaves one row per default."""
    seed_categories()
    seed_categories()
    assert Category.objects.count() == len(DEFAULT_CATEGORIES)


def test_seed_keeps_staff_edits() -> None:
    """A renamed default is not overwritten or duplicated."""
    seed_categories()
    Category.objects.filter(slug="general").update(name="Chat", position=99)
    seed_categories()
    category = Category.objects.get(slug="general")
    assert (category.name, category.position) == ("Chat", 99)
    assert Category.objects.count() == len(DEFAULT_CATEGORIES)


def test_seed_creates_announcements_category() -> None:
    """The announcements category exists and sorts first after seeding."""
    seed_categories()
    first = Category.objects.order_by("position").first()
    assert first is not None
    assert (first.slug, first.name) == ("announcements", "Announcements")
