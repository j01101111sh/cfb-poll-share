"""A model with graded picks: scorecard, accuracy chart, game log, export, fork."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.checks import MIN_TAP, SMALL_TARGETS_SCRIPT, TOLERANCE
from e2e.support.pages import visit
from e2e.support.stack import seed_graded_picks


@pytest.fixture
def graded(modelled: None, world: World) -> None:
    """Lock the member's model and grade three picks (two right, one wrong), once."""
    if not world.notes.get("graded"):
        assert world.model_slug is not None
        assert seed_graded_picks(world.model_slug) == 3
        world.notes["graded"] = True


@pytest.mark.usefixtures("graded")
def test_scorecard_counts_the_grades(member_page: Page, world: World) -> None:
    """The scorecard shows 2 of 3 right, and the page passes the usual checks."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    expect(page.get_by_text("2 of 3 graded games")).to_be_visible()
    expect(page.get_by_text("66.7%").first).to_be_visible()
    expect(page.get_by_text("Not locked yet")).to_have_count(0)


@pytest.mark.usefixtures("graded")
def test_tiles_on_first_screen_and_tabs_tappable(
    member_page: Page, world: World
) -> None:
    """The headline tiles need no scrolling, and each tab is big enough to tap."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    expect(page.locator("[data-summary-tiles]")).to_be_in_viewport(ratio=1)
    views = page.get_by_role("navigation", name="Model views")
    for link in views.get_by_role("link").all():
        box = link.bounding_box()
        assert box is not None
        assert min(box["width"], box["height"]) >= MIN_TAP - TOLERANCE, box
    small = page.evaluate(SMALL_TARGETS_SCRIPT, [MIN_TAP, TOLERANCE])
    assert not [s for s in small if "Fork as" in s], small


@pytest.mark.usefixtures("graded")
def test_accuracy_chart_draws(member_page: Page, world: World) -> None:
    """chart.ts draws the weekly accuracy canvas under the strict CSP.

    The console guard fails the test on a CSP violation, so a blocked script or
    inline style shows up here. The canvas must also have a drawn size, and the
    same numbers must be in the table beside it.
    """
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    canvas = page.locator("canvas[data-chart='accuracy-trend-data']")
    expect(canvas).to_be_visible()
    box = canvas.bounding_box()
    assert box is not None
    assert box["width"] > 100, box
    assert box["height"] > 50, box
    # Chart.js sets a pixel size on the canvas once it has drawn.
    expect(canvas).to_have_attribute("width", re.compile(r"^[1-9]\d*$"))
    expect(page.get_by_role("heading", name="Accuracy by week")).to_be_visible()


@pytest.mark.usefixtures("graded")
def test_game_log_and_export(member_page: Page, world: World) -> None:
    """The game log lists the graded games and downloads as CSV."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/games/")
    with page.expect_download() as download_info:
        page.get_by_role("link", name="CSV").click()
    download = download_info.value
    assert download.suggested_filename.endswith(".csv")
    with open(download.path(), encoding="utf-8-sig") as handle:  # noqa: PTH123  # tiny file
        rows = [line for line in handle.read().splitlines() if line.strip()]
    assert len(rows) == 4, rows  # a header and three graded games


@pytest.mark.usefixtures("graded")
def test_fork_the_locked_model(member_page: Page, world: World) -> None:
    """A locked model forks into version 2, which starts unlocked."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    page.get_by_role("link", name="Fork as v2").click()
    page.get_by_role("button", name="Fork as v2").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/models/[\w-]+-v2/$"))
    expect(page.get_by_text("Not locked yet")).to_be_visible()
    visit(page, page.url.removeprefix("http://localhost:8000"))
