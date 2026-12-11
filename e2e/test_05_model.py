"""A member makes a predictive model, replays a season, and reads the scorecard."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.checks import assert_page_ok
from e2e.support.config import VIEWPORTS
from e2e.support.pages import visit
from e2e.support.stack import manage


def test_make_a_predictive_model(member_page: Page, world: World) -> None:
    """The owner turns the ranking into a model and lands on its page."""
    page = member_page
    visit(page, f"/rankings/{world.ranking_slug}/make-predictive/")
    page.get_by_label("Name").fill(f"E2E model {world.label}")
    page.get_by_role("button", name="Make predictive model").click()
    page.wait_for_load_state("networkidle")

    expect(page).to_have_url(re.compile(r"/models/[\w-]+/$"))
    expect(page.get_by_text("Not locked yet")).to_be_visible()
    world.model_slug = page.url.rstrip("/").rsplit("/", 1)[-1]
    visit(page, f"/models/{world.model_slug}/")


def test_replay_harness_passes(viewport_name: str) -> None:
    """The replay harness plays the sample season and its audit holds.

    The command fails if a pick came late, a locked model changed, a game was
    graded early, or a second run differs from the first. It rolls back, so the
    stack's data is left as it was. It is a command-line check, so it runs on
    the first viewport pass only.
    """
    if viewport_name != next(iter(VIEWPORTS)):
        pytest.skip("command-line check, run once on the first viewport pass")
    output = manage("replay_season", "--single", timeout=600)
    assert re.search(r"Replayed 2025: \d+ final games", output), output
    assert re.search(r"Digest [0-9a-f]{12}", output), output


def test_scorecard_and_game_log(member_page: Page, world: World) -> None:
    """The model's page shows its scorecard, and its game log and picks render.

    The committed sample season is too small for the model to make picks, so
    the scorecard is in its empty state. Its sections must still render.
    """
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    expect(page.get_by_role("heading", name="Status")).to_be_visible()
    expect(page.get_by_role("heading", name="Audit log")).to_be_visible()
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
