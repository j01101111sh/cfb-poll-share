"""The New ranking button opens a menu of ranking types (#865)."""

import re

from playwright.sync_api import Browser, Page, expect

from e2e.support.checks import (
    assert_accessible,
    assert_no_sideways_scroll,
    assert_page_ok,
)
from e2e.support.config import CONFIG
from e2e.support.pages import visit


def test_menu_opens_by_keyboard_and_leads_to_a_type(member_page: Page) -> None:
    """Open with Enter, move with the arrows, close with Escape, then choose."""
    page = member_page
    visit(page, "/rankings/")
    button = page.locator("summary", has_text="New ranking")
    menu = page.locator("#new-ranking-menu")
    expect(menu).to_be_hidden()

    button.press("Enter")
    expect(menu).to_be_visible()
    expect(button).to_have_attribute("aria-expanded", "true")
    assert_no_sideways_scroll(page)
    assert_accessible(page)

    page.keyboard.press("ArrowDown")
    expect(menu.get_by_role("link", name=re.compile("^Weighted"))).to_be_focused()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(button).to_be_focused()
    expect(button).to_have_attribute("aria-expanded", "false")

    button.click()
    page.get_by_role("heading", level=1).click(force=True)
    expect(menu).to_be_hidden()

    button.click()
    menu.get_by_role("link", name=re.compile("^Formula")).click()
    expect(page).to_have_url(re.compile(r"/rankings/new/formula/$"))
    assert_page_ok(page)


def test_menu_works_without_javascript(browser: Browser, member_page: Page) -> None:
    """With scripts off the button still opens the list and the links work."""
    context = browser.new_context(
        base_url=CONFIG.base_url,
        java_script_enabled=False,
        storage_state=member_page.context.storage_state(),
        viewport=member_page.viewport_size,
    )
    try:
        page = context.new_page()
        assert page.goto("/rankings/") is not None
        page.locator("summary", has_text="New ranking").click()
        page.locator("#new-ranking-menu").get_by_role(
            "link", name=re.compile("^Consensus")
        ).click()
        expect(page).to_have_url(re.compile(r"/rankings/new/consensus/$"))
    finally:
        context.close()
