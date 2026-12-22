"""Tests for the shared list of ranking types and the New ranking menu."""

import re

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.services.ranking_types import RANKING_TYPES, available_ranking_types

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

GALLERY = "/rankings/"
MENU = re.compile(r'<ul id="new-ranking-menu".*?</ul>', re.DOTALL)


def _page(client: Client) -> str:
    """Return the rankings page as a signed-in member sees it."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client.get(GALLERY).content.decode()


def _menu_links(html: str) -> list[str]:
    """Return the addresses in the New ranking menu, in order."""
    found = MENU.search(html)
    assert found is not None
    return [str(link) for link in re.findall(r'href="([^"]+)"', found.group())]


def test_menu_lists_every_type_then_import(client: Client) -> None:
    """The menu offers each type in order, Weighted first, then recipe import."""
    expected = [reverse(kind.url_name) for kind in RANKING_TYPES]
    assert _menu_links(_page(client)) == [*expected, reverse("rankings:import_recipe")]
    assert expected[0] == reverse("rankings:new")


def test_switched_off_type_leaves_menu_and_grid(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A feature switched off removes its type from both places."""
    monkeypatch.setenv("FEATURE_RANKING_POINTS", "false")
    html = _page(client)
    assert reverse("rankings:new_points") not in html
    assert reverse("rankings:new") in _menu_links(html)
    assert reverse("rankings:new_formula") in _menu_links(html)
    assert len(available_ranking_types()) == len(RANKING_TYPES) - 1


def test_menu_is_on_every_tab(client: Client) -> None:
    """The button keeps its menu on the list tabs, where the grid is not shown."""
    _page(client)
    html = client.get(GALLERY, {"tab": "all"}).content.decode()
    assert reverse("rankings:new_consensus") in _menu_links(html)
