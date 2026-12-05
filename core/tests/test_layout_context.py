"""Tests for the context processor that feeds the base layout."""

from django.test import RequestFactory
from pytest_django.fixtures import Settings

from core.context_processors.layout import layout


def test_layout_context_has_site_name(rf: RequestFactory, settings: Settings) -> None:
    """The display name comes from the ``SITE_NAME`` setting."""
    settings.SITE_NAME = "Saturday Numbers"
    assert layout(rf.get("/"))["site_name"] == "Saturday Numbers"


def test_layout_context_nav_skips_sections_without_pages(rf: RequestFactory) -> None:
    """Only sections whose page exists are listed: Leaderboards and Rankings."""
    nav = layout(rf.get("/"))["primary_nav"]
    assert isinstance(nav, list)
    assert [item.label for item in nav] == ["Leaderboards", "Rankings"]
