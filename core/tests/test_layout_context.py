"""Tests for the context processor that feeds the base layout."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from django.test import RequestFactory
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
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


def _labels(request: HttpRequest) -> list[str]:
    """Return the labels of the primary nav built for ``request``."""
    nav = layout(request)["primary_nav"]
    assert isinstance(nav, list)
    return [item.label for item in nav]


def test_layout_context_nav_shows_operations_to_staff_only(rf: RequestFactory) -> None:
    """The Operations link is in the nav for active staff and nobody else."""
    anonymous = rf.get("/")
    anonymous.user = AnonymousUser()
    staff = rf.get("/")
    staff.user = UserFactory.create(staff=True)
    member = rf.get("/")
    member.user = UserFactory.create()
    assert "Operations" not in _labels(anonymous)
    assert "Operations" not in _labels(member)
    assert "Admin site" not in _labels(anonymous)
    assert "Admin site" not in _labels(member)
    assert _labels(staff)[-2:] == ["Operations", "Admin site"]


def test_layout_context_has_docs_url(rf: RequestFactory, settings: Settings) -> None:
    """The Help link address comes from the ``DOCS_URL`` setting."""
    settings.DOCS_URL = "https://docs.example.test/"
    assert layout(rf.get("/"))["docs_url"] == "https://docs.example.test/"
