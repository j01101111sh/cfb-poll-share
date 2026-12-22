"""Tests for the tabs of the model detail page (#855)."""

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel
from predictions.services.model_tabs import ModelTab, parse_tab, tab_links
from predictions.services.scorecard import build_scorecard
from predictions.services.summary_tiles import build_summary_tiles
from predictions.services.upcoming_picks import upcoming_picks
from predictions.tests.factories import (
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

# What the page cost before it was split into tabs, for a locked, graded model.
QUERIES_BEFORE_TABS = 25

# A heading or line that only one tab renders.
TAB_MARKERS = {
    ModelTab.OVERVIEW: 'id="status-title"',
    ModelTab.PICKS: "See the rest-of-season projection",
    ModelTab.RECIPE: 'id="recipe-title"',
    ModelTab.VERSIONS: 'id="versions-title"',
    ModelTab.ACTIVITY: 'id="audit-title"',
}


def _client(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(
        username=getattr(user, "username"),  # noqa: B009  # user is a User
        password=DEFAULT_PASSWORD,
    )
    return client


def _page(client: Client, model: PredictiveModel, query: str = "") -> str:
    """Return the model page's HTML for ``query``."""
    response = client.get(reverse("predictions:model", args=[model.slug]) + query)
    assert response.status_code == 200
    return response.content.decode()


def _graded_model() -> PredictiveModel:
    """Return a locked model with a season of graded games."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    ModelSeasonSummaryFactory.create(model=model, graded=10, su_correct=7)
    return model


@pytest.mark.parametrize("value", [None, "", "nope", "Overview"])
def test_unknown_tab_means_overview(value: str | None) -> None:
    """Anything that is not a tab name falls back to the overview."""
    assert parse_tab(value) is ModelTab.OVERVIEW


def test_tab_links_keep_the_season() -> None:
    """Every tab link carries the season filter when one is set."""
    assert [href for _, _, href in tab_links("2025")] == [
        f"?tab={tab.value}&season=2025" for tab in ModelTab
    ]
    assert tab_links("")[0][2] == "?tab=overview"


@pytest.mark.parametrize("tab", list(ModelTab))
def test_each_tab_renders_only_its_own_content(tab: ModelTab) -> None:
    """A tab shows its own section, marks itself current and hides the others."""
    model = _graded_model()
    page = _page(_client(model.owner), model, f"?tab={tab.value}")
    for other, marker in TAB_MARKERS.items():
        assert (marker in page) is (other is tab), other
    assert page.count('aria-current="page"') >= 1
    assert f'href="?tab={tab.value}"' in page


def test_season_filter_is_kept_across_tabs() -> None:
    """A chosen season stays in every tab link."""
    model = _graded_model()
    season = build_scorecard(model).seasons[0]
    page = _page(_client(model.owner), model, f"?tab=recipe&season={season}")
    for tab in ModelTab:
        assert f"?tab={tab.value}&amp;season={season}" in page


def test_overview_tiles_come_before_status() -> None:
    """The headline numbers are the first thing on a graded model's page."""
    model = _graded_model()
    page = _page(_client(model.owner), model)
    assert page.index("data-summary-tiles") < page.index('id="status-title"')


def test_no_graded_games_shows_no_tiles_or_charts() -> None:
    """With nothing graded the page explains, with no tiles and no canvas."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    page = _page(_client(model.owner), model)
    assert "No games have been graded yet" in page
    assert "data-summary-tiles" not in page
    assert "<canvas" not in page


@pytest.mark.parametrize("query", ["", "?tab=picks"])
def test_unlocked_model_previews_and_has_no_scorecard(query: str) -> None:
    """An unlocked model shows the preview, labelled not locked, on both tabs."""
    model = PredictiveModelFactory.create()
    page = _page(_client(model.owner), model, query)
    assert 'id="preview-title"' in page
    assert "Not locked" in page
    assert "Scorecard" not in page


@pytest.mark.parametrize("tab", list(ModelTab))
def test_fork_and_simulate_are_for_the_owner(tab: ModelTab) -> None:
    """No tab offers another member Fork or Simulate."""
    model = _graded_model()
    page = _page(_client(UserFactory.create()), model, f"?tab={tab.value}")
    assert "Fork as" not in page
    assert "Simulate as of a past week" not in page
    assert "Pin" in page


def test_owner_of_a_locked_model_has_fork_in_the_header_and_form() -> None:
    """The header links to the fork form, which is on the versions tab."""
    model = _graded_model()
    client = _client(model.owner)
    assert 'href="?tab=versions#fork"' in _page(client, model)
    assert 'id="fork"' in _page(client, model, "?tab=versions")


@pytest.mark.parametrize("tab", list(ModelTab))
def test_data_and_query_count_match_the_single_page(tab: ModelTab) -> None:
    """Each tab gets the same data and costs no more queries than before."""
    model = _graded_model()
    client = _client(model.owner)
    url = reverse("predictions:model", args=[model.slug]) + f"?tab={tab.value}"
    client.get(url)
    with CaptureQueriesContext(connection) as queries:
        response = client.get(url)
    assert len(queries) <= QUERIES_BEFORE_TABS
    context = response.context
    assert context["card"] == build_scorecard(model)
    assert context["summary"] == build_summary_tiles(context["card"])
    assert len(context["upcoming"].rows) == len(upcoming_picks(model).rows)
