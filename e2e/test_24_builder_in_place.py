"""The stat ranking builder adds and removes stats in place, and works without JavaScript."""

import re
import secrets

from playwright.sync_api import Browser, Page, expect

from e2e.conftest import World
from e2e.support.config import CONFIG
from e2e.support.pages import visit

SEASON = "2025"
RUSHING = re.compile("^Rushing yards per game")


def _open_template(page: Page, title: str, *, checked: bool = True) -> None:
    """Open the builder from the Balanced efficiency template and name it.

    ``checked`` runs the page checks, which need JavaScript.
    """
    if checked:
        visit(page, "/rankings/new/")
    else:
        assert page.goto("/rankings/new/") is not None
    page.get_by_role("link", name="Balanced efficiency").click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)


def _save(page: Page, title: str) -> None:
    """Press Save and wait for the finished ranking."""
    page.get_by_role("button", name="Save ranking").click()
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()


def test_add_and_remove_update_in_place(member_page: Page, world: World) -> None:
    """Add and remove swap the stat list without a reload and keep place and focus."""
    page = member_page
    title = f"E2E in place {world.label}-{secrets.token_hex(2)}"
    _open_template(page, title)
    rows = page.locator("[data-component-row]")
    before = rows.count()
    assert before > 1
    # A value set on window is lost if the page reloads.
    page.evaluate("window.__builderMarker = 'same page'")

    page.get_by_text("Add a stat", exact=True).click()
    button = page.get_by_role("button", name=RUSHING).first
    button.scroll_into_view_if_needed()
    scroll_before = page.evaluate("window.scrollY")
    button.click()
    expect(rows).to_have_count(before + 1)
    assert page.evaluate("window.__builderMarker") == "same page"
    assert abs(page.evaluate("window.scrollY") - scroll_before) <= 2
    # What was typed outside the stat list survives, and the new weight has focus.
    expect(page.get_by_label("Title")).to_have_value(title)
    expect(rows.last.locator("[data-weight-number]")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Added")
    # The picker stays open for the next stat, minus the one just added.
    expect(page.get_by_role("button", name=RUSHING)).to_have_count(0)

    page.get_by_role("button", name=re.compile("^Remove")).first.click()
    expect(rows).to_have_count(before)
    assert page.evaluate("window.__builderMarker") == "same page"
    expect(page.locator("#stats-title")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Removed")
    expect(page.get_by_label("Title")).to_have_value(title)

    _save(page, title)


def test_builder_works_without_javascript(
    member_page: Page, browser: Browser, world: World
) -> None:
    """With JavaScript off the buttons post the whole page and Save still works."""
    # Same sign-in and viewport as this pass, with scripts turned off.
    context = browser.new_context(
        storage_state=member_page.context.storage_state(),
        viewport=member_page.viewport_size,
        base_url=CONFIG.base_url,
        java_script_enabled=False,
    )
    try:
        page = context.new_page()
        title = f"E2E no js {world.label}-{secrets.token_hex(2)}"
        _open_template(page, title, checked=False)
        rows = page.locator("[data-component-row]")
        before = rows.count()
        page.get_by_text("Add a stat", exact=True).click()
        page.get_by_role("button", name=RUSHING).first.click()
        expect(rows).to_have_count(before + 1)
        expect(page).to_have_url(re.compile(r"/rankings/new/"))
        expect(page.get_by_label("Title")).to_have_value(title)
        page.get_by_role("button", name=re.compile("^Remove")).first.click()
        expect(rows).to_have_count(before)
        _save(page, title)
    finally:
        context.close()
