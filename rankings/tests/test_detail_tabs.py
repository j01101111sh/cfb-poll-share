"""The tabs of a ranking's page."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig, Visibility
from rankings.services.detail_tabs import DetailTab, parse_tab, tab_choices
from rankings.tests.support_results import build_ranking

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _login(client: Client, user: User | None) -> Client:
    """Sign ``client`` in as ``user``."""
    assert user is not None
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _url(config: RankingConfig) -> str:
    """Return the ranking page URL."""
    return reverse("rankings:detail", kwargs={"slug": config.slug})


def test_parse_tab_defaults_to_results() -> None:
    """Unknown or missing values mean the results tab."""
    assert parse_tab(None) is DetailTab.RESULTS
    assert parse_tab("nope") is DetailTab.RESULTS
    assert parse_tab("recipe") is DetailTab.RECIPE


def test_models_tab_needs_a_model() -> None:
    """The models tab is offered and accepted only when there are models."""
    assert parse_tab("models") is DetailTab.RESULTS
    assert parse_tab("models", has_models=True) is DetailTab.MODELS
    assert "models" not in [value for value, _ in tab_choices()]
    assert "models" in [value for value, _ in tab_choices(has_models=True)]


def test_each_tab_shows_its_own_section(client: Client) -> None:
    """Results is the default; recipe and tools hold their own sections."""
    config = build_ranking().config
    _login(client, config.owner)
    results = client.get(_url(config)).content.decode()
    assert 'id="results-title"' in results
    assert 'id="recipe-title"' not in results
    recipe = client.get(f"{_url(config)}?tab=recipe").content.decode()
    assert 'id="recipe-title"' in recipe
    assert 'id="results-title"' not in recipe
    tools = client.get(f"{_url(config)}?tab=tools").content.decode()
    assert 'id="tools-title"' in tools
    assert reverse("rankings:compare") in tools


def test_tab_links_keep_the_week_and_poll(client: Client) -> None:
    """Switching tabs keeps the poll and week in the query string."""
    config = build_ranking().config
    _login(client, config.owner)
    body = client.get(f"{_url(config)}?poll=ap&week=3").content.decode()
    assert "tab=recipe&amp;week=3&amp;poll=ap" in body


def test_header_action_follows_the_viewer(client: Client) -> None:
    """The owner gets Edit; another member who may open it gets Fork."""
    config = build_ranking().config
    config.visibility = Visibility.INSTANCE_PUBLIC
    config.save()
    _login(client, config.owner)
    owner_page = client.get(_url(config)).content.decode()
    assert "Edit this ranking" in owner_page
    assert "Fork this ranking" not in owner_page
    _login(client, UserFactory.create())
    other_page = client.get(_url(config)).content.decode()
    assert "Fork this ranking" in other_page
    assert "Edit this ranking" not in other_page


def test_more_menu_lists_the_owner_actions(client: Client) -> None:
    """Make predictive model is for the owner; Download recipe and Back are for all."""
    config = build_ranking().config
    config.visibility = Visibility.INSTANCE_PUBLIC
    config.save()
    _login(client, config.owner)
    owner_page = client.get(_url(config)).content.decode()
    assert "Make predictive model" in owner_page
    assert "Back to the gallery" in owner_page
    _login(client, UserFactory.create())
    other_page = client.get(_url(config)).content.decode()
    assert "Make predictive model" not in other_page
    assert "Back to the gallery" in other_page


def test_models_tab_link_appears_only_with_a_visible_model(client: Client) -> None:
    """Without a model the tab is absent and ?tab=models shows the results."""
    config = build_ranking().config
    _login(client, config.owner)
    body = client.get(f"{_url(config)}?tab=models").content.decode()
    assert "?tab=models\"" not in body
    assert 'id="results-title"' in body


def test_anonymous_visitors_are_sent_to_sign_in(client: Client) -> None:
    """A tab URL needs sign-in like the rest of the page."""
    config = build_ranking().config
    response = client.get(f"{_url(config)}?tab=recipe")
    assert response.status_code == 302


def test_htmx_results_request_returns_only_the_results(client: Client) -> None:
    """Changing the week swaps the results section, not the tabs."""
    config = build_ranking().config
    _login(client, config.owner)
    response = client.get(_url(config), headers={"HX-Request-Type": "partial"})
    body = response.content.decode()
    assert "Ranking views" not in body
    assert "<html" not in body
