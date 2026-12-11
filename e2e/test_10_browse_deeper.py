"""Deeper browsing: matchup, players, conferences, drawers, columns and live search."""

import re

from playwright.sync_api import Page, expect

from e2e.support.checks import assert_page_ok
from e2e.support.pages import visit


def test_matchup_with_two_teams(page: Page) -> None:
    """Choosing two teams and comparing shows the side-by-side bars."""
    visit(page, "/matchup/")
    page.locator("select[name=team]").select_option(index=1)
    page.locator("select[name=vs]").select_option(index=2)
    page.get_by_role("button", name="Compare").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"team=\d+.*vs=\d+|vs=\d+.*team=\d+"))
    expect(
        page.get_by_role("heading", name=re.compile("against FBS teams"))
    ).to_be_visible()
    assert_page_ok(page)


def test_player_filters(page: Page) -> None:
    """The player board takes a category and a filter without breaking.

    The synthetic sample has no players, so the board is empty and there is no
    profile to open; the empty state and the filter form still have to work.
    """
    visit(page, "/leaderboards/players/")
    page.get_by_role("link", name="Passing").first.click()
    expect(page).to_have_url(re.compile(r"category=passing"))
    assert_page_ok(page)
    page.get_by_role("button", name="Apply", exact=True).click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"category=passing"))
    assert_page_ok(page)


def test_conference_strength(page: Page) -> None:
    """The conference strength table renders."""
    visit(page, "/conferences/")
    expect(page.get_by_role("table")).to_be_visible()


def test_table_drawer(page: Page) -> None:
    """A row's hidden columns open in a drawer, and aria-expanded follows the button."""
    visit(page, "/leaderboards/")
    toggle = page.locator("[data-drawer-toggle]").first
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    drawer = page.locator(f"#{toggle.get_attribute('aria-controls')}")
    expect(drawer).to_be_visible()
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    assert_page_ok(page)


def test_navigation_drawer_on_a_phone(page: Page, viewport_name: str) -> None:
    """The menu button opens the navigation drawer, and Escape closes it."""
    if viewport_name.startswith("desktop"):
        return
    visit(page, "/")
    page.get_by_role("button", name="Open menu").click()
    drawer = page.locator("#nav-drawer")
    expect(drawer).to_be_visible()
    expect(drawer.get_by_role("link", name="Leaderboards")).to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).to_be_hidden()


def _open_columns(page: Page) -> None:
    """Open the column picker unless a custom choice already opened it."""
    details = page.locator("details", has=page.get_by_text("Columns")).first
    if details.get_attribute("open") is None:
        details.locator("summary").click()


def test_save_columns_as_a_member(member_page: Page) -> None:
    """A member picks columns, saves them as a default, and sees them again."""
    page = member_page
    visit(page, "/leaderboards/?category=offense")
    _open_columns(page)
    boxes = page.locator("input[type=checkbox][name=cols]")
    checked = boxes.evaluate_all("els => els.filter(e => e.checked).length")
    assert checked >= 1
    # Toggle the first column off or on, whichever is allowed.
    boxes.first.set_checked(not boxes.first.is_checked())
    page.get_by_role("button", name="Apply columns").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"cols="))
    _open_columns(page)
    page.get_by_role("button", name="Save as my default").click()
    page.wait_for_load_state("networkidle")
    # With no cols in the address, the saved default applies.
    visit(page, "/leaderboards/?category=offense")
    _open_columns(page)
    expect(page.get_by_text("You are seeing your saved default")).to_be_visible()
    # Put things back so later passes start from the default.
    page.get_by_role("button", name="Clear my default").click()
    page.wait_for_load_state("networkidle")


def test_live_search_as_you_type(page: Page, viewport_name: str) -> None:
    """Typing in the search box shows results, and Enter follows the first."""
    if viewport_name.startswith("desktop"):
        visit(page, "/")
    else:
        # A phone has no header box, so it uses the search page's own.
        visit(page, "/search/")
    box = page.locator("[data-search-input]:visible").first
    box.fill("Birkdal")
    option = page.get_by_role("option", name=re.compile("Birkdale")).first
    expect(option).to_be_visible()
    option.click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/teams/\d+/"))
    assert_page_ok(page)
