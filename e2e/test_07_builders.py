"""A member builds rankings with the formula and hand-ordered builders."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.pages import builder_step, visit


def test_formula_builder(member_page: Page, world: World) -> None:
    """A typed formula previews by itself, then saves as a ranking."""
    page = member_page
    visit(page, "/rankings/new/formula/")
    title = f"E2E formula {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option("2025")
    page.locator("#id_formula").fill("yards_per_play * 10")
    # The preview refreshes through htmx after the form settles.
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    # The stat picker's Insert buttons are shown by JavaScript (formula-builder.ts).
    page.get_by_text("Stat names").click()
    page.get_by_role("button", name=re.compile("^Insert")).first.click()
    expect(page.locator("#id_formula")).to_have_value(
        re.compile(r"yards_per_play \* 10.+")
    )
    page.locator("#id_formula").fill("yards_per_play * 10")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()


def test_a_bad_formula_is_explained(member_page: Page) -> None:
    """An unknown stat name is refused on save with a message, not a crash."""
    page = member_page
    visit(page, "/rankings/new/formula/")
    page.get_by_label("Title").fill("E2E bad formula")
    page.get_by_label("Season", exact=True).select_option("2025")
    page.locator("#id_formula").fill("no_such_stat + 1")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/new/formula/"))
    expect(page.get_by_role("alert").first).to_be_visible()


def test_manual_builder(member_page: Page, world: World) -> None:
    """Add teams, reorder them with the buttons, and save the order."""
    page = member_page
    visit(page, "/rankings/new/manual/")
    page.get_by_label("Title").fill(f"E2E hand-ordered {world.label}")
    page.get_by_label("Season", exact=True).select_option("2025")
    page.get_by_label("Week", exact=True).fill("1")
    # The team list follows the season, and refreshes when Add team is pressed.
    page.get_by_role("button", name="Add team").click()
    page.wait_for_load_state("networkidle")
    for _ in range(3):
        page.get_by_label("Add a team").select_option(index=1)
        page.get_by_role("button", name="Add team").click()
        page.wait_for_load_state("networkidle")
    items = page.locator("[data-reorder-item]")
    expect(items).to_have_count(3)
    first = items.nth(0).get_attribute("data-reorder-label")
    # Move the first team down one place: it is second afterwards.
    items.nth(0).get_by_role("button", name=re.compile("^Move .* down")).click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("[data-reorder-item]").nth(1)).to_have_attribute(
        "data-reorder-label", first or ""
    )
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_text(first or "")).to_be_visible()


@pytest.mark.usefixtures("ranked")
@pytest.mark.one_viewport
def test_excel_export(member_page: Page, world: World) -> None:
    """The ranking's Excel link downloads a real .xlsx workbook."""
    page = member_page
    visit(page, f"/r/{world.ranking_slug}/")
    with page.expect_download() as download_info:
        page.get_by_role("link", name="Excel").click()
    download = download_info.value
    assert download.suggested_filename.endswith(".xlsx")
    with open(download.path(), "rb") as handle:  # noqa: PTH123  # tiny file
        assert handle.read(2) == b"PK", "an .xlsx file is a zip archive"


def test_prior_options_show_only_when_they_apply(member_page: Page) -> None:
    """The prior weight and fade-out appear only for the modes that read them."""
    page = member_page
    visit(page, "/rankings/new/")
    builder_step(page, "Games")
    mode = page.get_by_label("Prior-year stats")
    weight = page.get_by_label("Prior weight", exact=True)
    fade = page.get_by_label("Fades out after (games)")
    # The default, current season only, reads neither.
    expect(weight).to_be_hidden()
    expect(fade).to_be_hidden()
    mode.select_option("fixed")
    expect(weight).to_be_visible()
    expect(fade).to_be_hidden()
    mode.select_option("decaying")
    expect(weight).to_be_visible()
    expect(fade).to_be_visible()
    mode.select_option("off")
    expect(weight).to_be_hidden()
