"""Tests for the context processor that feeds the base layout."""

import pytest
from django.test import RequestFactory
from pytest_django.fixtures import Settings

from core.context_processors.layout import layout

pytestmark = pytest.mark.django_db


def test_layout_context_has_site_name(rf: RequestFactory, settings: Settings) -> None:
    """The display name comes from the ``SITE_NAME`` setting."""
    settings.SITE_NAME = "Saturday Numbers"
    assert layout(rf.get("/"))["site_name"] == "Saturday Numbers"


def test_layout_context_nav_lists_sections_with_pages(rf: RequestFactory) -> None:
    """Every primary section now has a page, so all four are listed."""
    nav = layout(rf.get("/"))["primary_nav"]
    assert isinstance(nav, list)
    assert [item.label for item in nav] == [
        "Leaderboards",
        "Rankings",
        "Predictions",
        "Forum",
    ]
