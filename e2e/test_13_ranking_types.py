"""A member builds the other ranking types: points, stages, consensus, adjusted, BCS."""

import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.pages import open_more_menu, visit

SEASON = "2025"


def _saved(page: Page, title: str) -> None:
    """Press Save and wait for the new ranking's page."""
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()


def test_points_builder(member_page: Page, world: World) -> None:
    """Add a scoring rule, see the preview, and save a game-points ranking."""
    page = member_page
    visit(page, "/rankings/new/points/")
    title = f"E2E points {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    # Each rule is added by a form post, which draws the page again.
    page.get_by_text("Add a rule", exact=True).click()
    page.get_by_role("button", name="Win the game").click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Points earned").fill("3")
    # Every team that played a game is ranked, so there are more than the three
    # with season stats.
    expect(page.get_by_text(re.compile(r"\d+ teams ranked"))).to_be_visible()
    _saved(page, title)
    expect(page.get_by_role("table")).to_be_visible()
    # The owner can reopen it in the same builder.
    visit(page, f"/rankings/{page.url.rstrip('/').rsplit('/', 1)[-1]}/points/")
    expect(page.get_by_label("Points earned")).to_have_value("3")


def test_points_builder_needs_a_rule(member_page: Page) -> None:
    """Saving with no rule is explained, not accepted."""
    page = member_page
    visit(page, "/rankings/new/points/")
    page.get_by_label("Title").fill("E2E empty points")
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/new/points/"))
    expect(page.get_by_role("alert").first).to_be_visible()


def test_stages_builder(member_page: Page, world: World) -> None:
    """Chain a formula stage into a combining stage and save the ranking."""
    page = member_page
    visit(page, "/rankings/new/stages/")
    title = f"E2E stages {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_text("Add a stage", exact=True).click()
    page.get_by_role("button", name="Formula", exact=True).click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Name").first.fill("Efficiency")
    page.get_by_label("Formula", exact=True).fill("yards_per_play * 10")
    page.get_by_text("Add a stage", exact=True).click()
    page.get_by_role("button", name="Combine earlier stages").click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Name").nth(1).fill("Final")
    page.get_by_label("Stage", exact=True).select_option(index=1)
    page.get_by_label("Weight").fill("1")
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    _saved(page, title)
    expect(page.get_by_role("table").first).to_be_visible()


def test_stages_builder_refuses_a_lone_formula(member_page: Page) -> None:
    """The last stage must combine earlier ones, so a single formula is refused."""
    page = member_page
    visit(page, "/rankings/new/stages/")
    page.get_by_label("Title").fill("E2E lone stage")
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_text("Add a stage", exact=True).click()
    page.get_by_role("button", name="Formula", exact=True).click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Formula", exact=True).fill("yards_per_play")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/new/stages/"))
    expect(page.get_by_role("alert").first).to_be_visible()


@pytest.mark.usefixtures("ranked")
def test_consensus_builder(member_page: Page, world: World) -> None:
    """Merge a poll and the member's own ranking, save, then open it to recompute."""
    page = member_page
    visit(page, "/rankings/new/consensus/")
    title = f"E2E consensus {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    # Week 1 has no games yet, so the member's ranking has no teams then.
    page.get_by_label("Week", exact=True).fill("4")
    # Each source is added by a form post, which draws the page again.
    for token in ("poll:ap", f"ranking:{world.ranking_slug}"):
        page.get_by_label("Add a source").select_option(token)
        page.get_by_role("button", name="Add source").click()
        page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name=re.compile("^Remove "))).to_have_count(2)
    _saved(page, title)
    slug = page.url.rstrip("/").rsplit("/", 1)[-1]
    visit(page, f"/rankings/{slug}/combine/")
    page.get_by_role("button", name="Recompute from saved sources").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))


def test_consensus_builder_needs_two_sources(member_page: Page) -> None:
    """One source is not a consensus: saving says so."""
    page = member_page
    visit(page, "/rankings/new/consensus/")
    page.get_by_label("Title").fill("E2E lone source")
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_label("Week", exact=True).fill("1")
    page.get_by_label("Add a source").select_option("poll:ap")
    page.get_by_role("button", name="Add source").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/new/consensus/"))
    expect(page.get_by_role("alert").first).to_be_visible()


@pytest.mark.usefixtures("ranked")
def test_adjust_a_ranking_by_hand(member_page: Page, world: World) -> None:
    """Copy a ranking, move and pin a team with a note, save, and see it marked."""
    page = member_page
    visit(page, f"/r/{world.ranking_slug}/")
    open_more_menu(page)
    page.get_by_role("button", name="Adjust by hand").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/[\w-]+/adjust/$"))
    visit(page, page.url)  # the page the redirect lands on gets the usual checks
    items = page.locator("[data-reorder-item]")
    count = items.count()
    assert count >= 2, "the sample ranking has at least two teams"
    first = items.nth(0).get_attribute("data-reorder-label")
    items.nth(0).get_by_role("button", name=re.compile("^Move .* down")).click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("[data-reorder-item]").nth(1)).to_have_attribute(
        "data-reorder-label", first or ""
    )
    page.locator("[data-reorder-item]").nth(0).get_by_role(
        "button", name=re.compile("^Pin ")
    ).click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name=re.compile("^Unpin "))).to_have_count(1)
    page.get_by_role("button", name="Save adjustments").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    visit(page, f"{urlsplit(page.url).path}?tab=recipe")
    expect(page.get_by_text("Human-adjusted").first).to_be_visible()


@pytest.mark.allow_console("422")  # the refusal is a 422, which the browser logs
def test_adjust_failure_page(member_page: Page, world: World) -> None:
    """A ranking with no ranked teams cannot be adjusted: the page says why."""
    page = member_page
    visit(page, "/rankings/new/formula/")
    page.get_by_label("Title").fill(f"E2E empty {world.label}")
    page.get_by_label("Season", exact=True).select_option(SEASON)
    # No team has a rating in the sample, and a team without one is left out.
    page.locator("#id_formula").fill("sp_rating")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    open_more_menu(page)
    page.get_by_role("button", name="Adjust by hand").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1, name="Cannot adjust")).to_be_visible()
    expect(page.get_by_role("alert")).to_be_visible()


def test_bcs_comparison(member_page: Page, world: World) -> None:
    """The BCS-style page shows its table, takes a ranking link name, and explains a bad one."""
    page = member_page
    visit(page, "/rankings/bcs/")
    expect(
        page.get_by_role("heading", level=1, name="BCS-style comparison")
    ).to_be_visible()
    expect(page.get_by_role("table").first).to_be_visible()
    page.get_by_label("Ranking link name (optional)").fill("no-such-ranking")
    page.get_by_role("button", name="Compare").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("No ranking has that link name.")).to_be_visible()
