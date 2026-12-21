"""A signed-out visitor browses the public pages: home, leaderboards, search."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.support.checks import assert_page_ok
from e2e.support.config import CONFIG
from e2e.support.pages import visit


def test_home_page(page: Page) -> None:
    """The home page loads, and its links reach the main sections."""
    visit(page, "/")
    nav = page.get_by_role("navigation", name="Primary")
    if not nav.is_visible():
        # On a phone the navigation sits behind the menu button.
        page.get_by_role("button", name="Open menu").click()
        nav = page.get_by_role("navigation", name="Primary")
    expect(nav.get_by_role("link", name="Leaderboards")).to_be_visible()


def test_team_leaderboard(page: Page) -> None:
    """Switch category and ranking stat, then open a team from a row."""
    visit(page, "/leaderboards/")
    expect(page.get_by_role("table")).to_be_visible()

    page.get_by_role("link", name="Defense").first.click()
    expect(page).to_have_url(re.compile(r"category=defense"))
    assert_page_ok(page)
    visit(page, "/leaderboards/?category=offense&stat=team.yards_per_play")
    expect(page.get_by_role("table")).to_be_visible()

    page.get_by_role(
        "link", name=re.compile(r"^(Birkdale|Dremfield|Iverbury)")
    ).first.click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/teams/[A-Za-z0-9]+/"))
    # The whole profile loads, not a fragment swapped into the board.
    expect(page.get_by_role("heading", level=1)).to_contain_text(
        re.compile(r"Birkdale|Dremfield|Iverbury")
    )
    visit(page, page.url.removeprefix(CONFIG.base_url))


def test_team_leaderboard_live_search(page: Page) -> None:
    """Typing in the team search filters the list in place, without a reload."""
    visit(page, "/leaderboards/")
    table = page.get_by_role("table")
    expect(table).to_be_visible()
    page.evaluate("window.liveSearchMarker = true")
    box = page.get_by_label("Search teams")
    box.click()
    box.press_sequentially("Birkd")
    expect(page).to_have_url(re.compile(r"q=Birkd"))
    expect(table.get_by_role("link", name=re.compile(r"^Birkdale"))).to_have_count(1)
    expect(table.get_by_role("link", name=re.compile(r"^Dremfield"))).to_have_count(0)
    # The page was not reloaded and the box kept focus and its text.
    assert page.evaluate("window.liveSearchMarker") is True
    expect(page.get_by_label("Search teams")).to_be_focused()
    expect(page.get_by_label("Search teams")).to_have_value("Birkd")
    page.get_by_label("Search teams").fill("")
    expect(table.get_by_role("link", name=re.compile(r"^Dremfield"))).to_have_count(1)


def test_player_leaderboard(page: Page) -> None:
    """The player leaderboard renders."""
    visit(page, "/leaderboards/players/")


def test_search_finds_a_team(page: Page) -> None:
    """The search page finds a team by a partial, misspelled name."""
    visit(page, "/search/?q=Birkdal")
    expect(page.get_by_role("option", name=re.compile("Birkdale"))).to_be_visible()


def test_matchup_page(page: Page) -> None:
    """The matchup comparator renders without a pair chosen."""
    visit(page, "/matchup/")


def test_exports_need_an_account(page: Page) -> None:
    """A signed-out visitor sees the leaderboard but no download links."""
    visit(page, "/leaderboards/")
    expect(page.get_by_role("link", name="CSV")).to_have_count(0)
    response = page.request.get("/leaderboards/export/?format=csv", max_redirects=0)
    assert response.status in {302, 401, 403, 404}


@pytest.mark.one_viewport
def test_leaderboard_csv_download(member_page: Page) -> None:
    """A member's CSV link downloads a file with a header row."""
    page = member_page
    visit(page, "/leaderboards/")
    with page.expect_download() as download_info:
        page.get_by_role("link", name="CSV").click()
    download = download_info.value
    assert download.suggested_filename.endswith(".csv")
    with open(download.path(), encoding="utf-8-sig") as handle:  # noqa: PTH123  # tiny file
        header = handle.readline()
    assert "team" in header.lower()
