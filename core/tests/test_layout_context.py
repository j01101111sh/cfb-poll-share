"""Tests for the context processor that feeds the base layout."""

from django.test import RequestFactory
from pytest_django.fixtures import Settings

from core.context_processors.layout import layout
from core.services.navigation import NavItem


def test_layout_context_has_site_name(rf: RequestFactory, settings: Settings) -> None:
    """The display name comes from the ``SITE_NAME`` setting."""
    settings.SITE_NAME = "Saturday Numbers"
    assert layout(rf.get("/"))["site_name"] == "Saturday Numbers"


def test_layout_context_nav_skips_sections_without_pages(rf: RequestFactory) -> None:
    """Only sections whose page exists are listed; rankings and predictions are not built."""
    nav = layout(rf.get("/"))["primary_nav"]
    assert [item.label for item in nav if isinstance(item, NavItem)] == ["Leaderboards"]
