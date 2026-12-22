"""A member makes a predictive model, replays a season, and reads the scorecard."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.checks import assert_page_ok
from e2e.support.journey import make_model
from e2e.support.pages import visit
from e2e.support.stack import manage


@pytest.mark.usefixtures("ranked")
def test_make_a_predictive_model(member_page: Page, world: World) -> None:
    """The owner turns the ranking into a model and lands on its page."""
    make_model(member_page, world)
    visit(member_page, f"/models/{world.model_slug}/")


@pytest.mark.one_viewport
def test_replay_harness_passes() -> None:
    """The replay harness plays the sample season and its audit holds.

    The command fails if a pick came late, a locked model changed, a game was
    graded early, or a second run differs from the first. It rolls back, so the
    stack's data is left as it was. It is a command-line check, so it runs on
    the first viewport pass only (``one_viewport``).
    """
    output = manage("replay_season", "--single", timeout=600)
    assert re.search(r"Replayed 2025: \d+ final games", output), output
    assert re.search(r"Digest [0-9a-f]{12}", output), output


@pytest.mark.usefixtures("modelled")
def test_scorecard_and_game_log(member_page: Page, world: World) -> None:
    """The model's page shows its scorecard, and its game log and picks render.

    The committed sample season is too small for the model to make picks, so
    the scorecard is in its empty state. Its sections must still render.
    """
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    expect(page.get_by_role("heading", name="Status")).to_be_visible()
    views = page.get_by_role("navigation", name="Model views")
    for name, heading in (
        ("Picks", None),
        ("Recipe", "Recipe"),
        ("Versions", "Versions"),
        ("Activity", "Audit log"),
    ):
        views.get_by_role("link", name=name).click()
        expect(views.get_by_role("link", name=name)).to_have_attribute(
            "aria-current", "page"
        )
        if heading:
            expect(page.get_by_role("heading", name=heading)).to_be_visible()
        assert_page_ok(page)
    visit(page, f"/models/{world.model_slug}/games/")
    visit(page, f"/models/{world.model_slug}/picks/")


def test_predictive_leaderboard(member_page: Page) -> None:
    """The predictive leaderboard renders and both orderings apply."""
    page = member_page
    visit(page, "/predictions/")
    page.get_by_label("Order by").select_option(label="SU versus Vegas")
    page.get_by_role("button", name="Apply").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/predictions/"))
    assert_page_ok(page)
    expect(
        page.get_by_role("heading", level=1, name="Predictive leaderboard")
    ).to_be_visible()
