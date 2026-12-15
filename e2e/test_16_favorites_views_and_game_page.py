"""Favorites (pins), saved leaderboard views and the game page."""

import re
import secrets

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import age_account
from e2e.support.pages import visit


def _open_columns(page: Page) -> None:
    """Open the column picker, which holds the save forms, unless it is open."""
    details = page.locator("details", has=page.get_by_text("Columns")).first
    if details.get_attribute("open") is None:
        details.locator("summary").click()


def _open_game_from_the_slate(page: Page) -> None:
    """Go to the week 1 slate and open its one game."""
    visit(page, "/predictions/week/1/")
    page.get_by_role("link", name="Sarkmoor at Vornville Polytechnic").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/games/\d+/$"))


def test_game_page_shows_the_game_and_links_back(member_page: Page) -> None:
    """The slate opens the game page: score, status, and links to both teams."""
    page = member_page
    _open_game_from_the_slate(page)
    expect(
        page.get_by_role("heading", level=1, name="Sarkmoor at Vornville Polytechnic")
    ).to_be_visible()
    expect(page.get_by_text("Final", exact=True)).to_be_visible()
    # The home side won 60 to 1; both scores are shown.
    expect(page.get_by_text("60", exact=True)).to_be_visible()
    expect(page.get_by_text("1", exact=True).first).to_be_visible()
    page.get_by_role("link", name="Vornville Polytechnic").first.click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/teams/\d+/$"))
    expect(
        page.get_by_role("heading", level=1, name=re.compile("Vornville Polytechnic"))
    ).to_be_visible()


def test_game_page_forum_thread_is_listed(
    member_page: Page, friend: Member, world: World
) -> None:
    """Discussing a game in the forum puts the thread on the game page."""
    age_account(friend.username)
    page = member_page
    _open_game_from_the_slate(page)
    game_path = re.sub(r"^https?://[^/]+", "", page.url)
    page.get_by_role("link", name="Discuss in the forum").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/forum/c/general/new/\?game=\d+"))
    title = f"Game thread {secrets.token_hex(3)}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Message").fill("What a blowout.")
    page.get_by_role("button", name="Post thread").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/forum/t/"))
    # The thread links back to the game, and the game lists the thread.
    page.get_by_role("link", name=re.compile("Sarkmoor")).click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(re.escape(game_path) + "$"))
    expect(page.get_by_role("link", name=title)).to_be_visible()


def test_pin_and_unpin_a_team(member_page: Page) -> None:
    """Pinning a team lists it on the home page; unpinning removes it again."""
    page = member_page
    _open_game_from_the_slate(page)
    page.get_by_role("link", name="Vornville Polytechnic").first.click()
    page.wait_for_load_state("networkidle")
    team_path = re.sub(r"^https?://[^/]+", "", page.url)

    page.get_by_role("button", name="Pin team").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(re.escape(team_path) + "$"))
    expect(page.get_by_role("button", name="Unpin team")).to_have_attribute(
        "aria-pressed", "true"
    )
    visit(page, "/")
    pins = page.get_by_role("list", name="Your pins")
    expect(pins.get_by_role("link", name=re.compile("Vornville"))).to_be_visible()

    visit(page, team_path)
    page.get_by_role("button", name="Unpin team").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name="Pin team")).to_have_attribute(
        "aria-pressed", "false"
    )
    visit(page, "/")
    expect(page.get_by_role("list", name="Your pins")).to_have_count(0)


@pytest.mark.usefixtures("modelled")
def test_pin_and_unpin_a_model(member_page: Page, world: World) -> None:
    """A model page has a Pin model button, and the pin shows on the home page."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/")
    page.get_by_role("button", name="Pin model").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name="Unpin model")).to_be_visible()
    visit(page, "/")
    expect(page.get_by_role("list", name="Your pins")).to_be_visible()
    visit(page, f"/models/{world.model_slug}/")
    page.get_by_role("button", name="Unpin model").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name="Pin model")).to_be_visible()


def test_saved_view_save_list_apply_rename_delete(member_page: Page) -> None:
    """Save a leaderboard view, find it in the list, reapply, rename and delete it."""
    page = member_page
    name = f"E2E view {secrets.token_hex(2)}"
    visit(page, "/leaderboards/?category=offense&season=2025")
    _open_columns(page)
    page.locator("#saved-view-name").fill(name)
    # Wait for the POST and its redirect: a bare networkidle wait can return
    # before the navigation starts, and the next visit() would cancel the save.
    with page.expect_navigation():
        page.get_by_role("button", name="Save view").click()

    visit(page, "/leaderboards/views/")
    expect(page.get_by_role("link", name=name)).to_be_visible()
    page.get_by_role("link", name=name).click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/leaderboards/\?"))
    expect(page).to_have_url(re.compile(r"category=offense"))
    expect(page.get_by_role("table")).to_be_visible()

    visit(page, "/leaderboards/views/")
    renamed = f"{name} renamed"
    page.get_by_label(f"New name for {name}").fill(renamed)
    with page.expect_navigation():
        page.get_by_role("button", name="Rename").click()
    expect(page.get_by_role("link", name=renamed)).to_be_visible()

    with page.expect_navigation():
        page.get_by_role("button", name=f"Delete {renamed}").click()
    expect(page.get_by_role("link", name=renamed)).to_have_count(0)
