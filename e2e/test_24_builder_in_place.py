"""The stat ranking builder adds and removes stats in place, and works without JavaScript."""

import re
import secrets

from playwright.sync_api import Browser, Page, expect

from e2e.conftest import World
from e2e.support.checks import assert_page_ok
from e2e.support.config import CONFIG
from e2e.support.pages import builder_step, builder_template, visit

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
    if checked:
        builder_template(page, "Balanced efficiency")
        builder_step(page, "Basics")
    else:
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

    builder_step(page, "Stats")
    page.get_by_role("link", name="Add a stat").click()
    button = page.get_by_role("button", name=RUSHING).first
    button.scroll_into_view_if_needed()
    scroll_before = page.evaluate("window.scrollY")
    button.click()
    expect(rows).to_have_count(before + 1)
    assert page.evaluate("window.__builderMarker") == "same page"
    assert abs(page.evaluate("window.scrollY") - scroll_before) <= 2
    # What was typed outside the stat list survives, and focus stays on the picker.
    expect(page.locator("#id_title")).to_have_value(title)
    expect(page.get_by_role("link", name="Add a stat")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Added")
    # The picker stays on screen for the next stat, minus the one just added.
    expect(page.get_by_role("button", name=RUSHING)).to_have_count(0)

    page.get_by_role("link", name=re.compile("^Your stats")).click()
    page.get_by_role("button", name=re.compile("^Remove")).first.click()
    expect(rows).to_have_count(before)
    assert page.evaluate("window.__builderMarker") == "same page"
    expect(page.locator("#stats-title")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Removed")
    expect(page.locator("#id_title")).to_have_value(title)

    _save(page, title)


def test_builder_steps_show_one_at_a_time(member_page: Page) -> None:
    """Each step passes the page checks, and a refused field opens its step."""
    page = member_page
    visit(page, "/rankings/new/")
    title = page.get_by_label("Title")
    mode = page.get_by_label("Prior-year stats")
    expect(title).to_be_visible()
    expect(mode).to_be_hidden()
    page.get_by_role("button", name="Next").click()
    expect(page.get_by_role("heading", name="Stats and weights")).to_be_visible()
    expect(title).to_be_hidden()
    assert_page_ok(page)
    for step in ("Games", "Review"):
        builder_step(page, step)
        assert_page_ok(page)
    expect(mode).to_be_hidden()
    # The empty, required title is on Basics, so Save goes back to it.
    page.get_by_role("button", name="Save ranking").click()
    expect(title).to_be_visible()
    expect(title).to_be_focused()


def test_builder_works_without_javascript(
    member_page: Page, browser: Browser, world: World
) -> None:
    """With JavaScript off the buttons post the whole page and Save still works."""
    page = _new_page(browser, member_page, scripts=False)
    try:
        title = f"E2E no js {world.label}-{secrets.token_hex(2)}"
        _open_template(page, title, checked=False)
        rows = page.locator("[data-component-row]")
        before = rows.count()
        page.get_by_role("button", name=RUSHING).first.click()
        expect(rows).to_have_count(before + 1)
        expect(page).to_have_url(re.compile(r"/rankings/new/"))
        expect(page.get_by_label("Title")).to_have_value(title)
        page.get_by_role("button", name=re.compile("^Remove")).first.click()
        expect(rows).to_have_count(before)
        _save(page, title)
    finally:
        page.context.close()


def _new_page(browser: Browser, member_page: Page, *, scripts: bool) -> Page:
    """Open a page signed in like ``member_page``, with scripts on or off."""
    context = browser.new_context(
        storage_state=member_page.context.storage_state(),
        viewport=member_page.viewport_size,
        base_url=CONFIG.base_url,
        java_script_enabled=scripts,
    )
    return context.new_page()


def _start(page: Page, path: str, title: str, *, checked: bool) -> None:
    """Open a builder page, name the ranking and pick the season."""
    if checked:
        visit(page, path)
    else:
        assert page.goto(path) is not None
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)


def test_points_builder_updates_in_place(member_page: Page, world: World) -> None:
    """Rules are added and removed without a reload, keeping focus and a status."""
    page = member_page
    title = f"E2E points in place {world.label}-{secrets.token_hex(2)}"
    _start(page, "/rankings/new/points/", title, checked=True)
    rows = page.locator("[data-rule-row]")
    page.evaluate("window.__builderMarker = 'same page'")

    page.get_by_text("Add a rule", exact=True).click()
    page.get_by_role("button", name="Win the game").click()
    expect(rows).to_have_count(1)
    expect(rows.last.get_by_label("Points earned")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Added Win the game")
    rows.last.get_by_label("Points earned").fill("3")
    page.get_by_text("Add a rule", exact=True).click()
    page.get_by_role("button", name="Lose the game").click()
    expect(rows).to_have_count(2)
    # Typed values survive the swap, and so does the title outside the section.
    expect(rows.first.get_by_label("Points earned")).to_have_value("3")
    expect(page.get_by_label("Title")).to_have_value(title)

    page.get_by_role("button", name=re.compile("^Remove rule 2")).click()
    expect(rows).to_have_count(1)
    expect(page.locator("#rules-title")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Removed")
    assert page.evaluate("window.__builderMarker") == "same page"
    _save(page, title)


def test_stages_builder_updates_in_place(member_page: Page, world: World) -> None:
    """Stages and terms are added and removed without a reload."""
    page = member_page
    title = f"E2E stages in place {world.label}-{secrets.token_hex(2)}"
    _start(page, "/rankings/new/stages/", title, checked=True)
    rows = page.locator("[data-stage-row]")
    page.evaluate("window.__builderMarker = 'same page'")

    page.get_by_text("Add a stage", exact=True).click()
    page.get_by_role("button", name="Formula", exact=True).click()
    expect(rows).to_have_count(1)
    expect(rows.last.get_by_label("Name")).to_be_focused()
    expect(page.locator("#builder-status")).to_contain_text("Added a Formula stage")
    rows.last.get_by_label("Name").fill("Efficiency")
    page.get_by_label("Formula", exact=True).fill("yards_per_play * 10")

    page.get_by_text("Add a stage", exact=True).click()
    page.get_by_role("button", name="Combine earlier stages").click()
    expect(rows).to_have_count(2)
    # An extra input on the combining stage, then take it away again.
    page.get_by_role("button", name="Add an input").click()
    expect(page.get_by_label("Stage", exact=True)).to_have_count(2)
    expect(page.get_by_label("Stage", exact=True).last).to_be_focused()
    page.get_by_role("button", name=re.compile("^Remove term 2")).click()
    expect(page.get_by_label("Stage", exact=True)).to_have_count(1)
    expect(page.locator("#stages-title")).to_be_focused()
    # The first stage's name survived all the swaps.
    expect(rows.first.get_by_label("Name")).to_have_value("Efficiency")

    page.get_by_label("Stage", exact=True).select_option(index=1)
    page.get_by_label("Weight").fill("1")
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    assert page.evaluate("window.__builderMarker") == "same page"
    _save(page, title)


def test_points_and_stages_work_without_javascript(
    member_page: Page, browser: Browser, world: World
) -> None:
    """With scripts off the buttons post the whole page and Save still works."""
    page = _new_page(browser, member_page, scripts=False)
    try:
        title = f"E2E points no js {world.label}-{secrets.token_hex(2)}"
        _start(page, "/rankings/new/points/", title, checked=False)
        rows = page.locator("[data-rule-row]")
        page.get_by_text("Add a rule", exact=True).click()
        page.get_by_role("button", name="Win the game").click()
        expect(rows).to_have_count(1)
        page.get_by_label("Points earned").fill("2")
        page.get_by_text("Add a rule", exact=True).click()
        page.get_by_role("button", name="Lose the game").click()
        expect(rows).to_have_count(2)
        page.get_by_role("button", name=re.compile("^Remove rule 2")).click()
        expect(rows).to_have_count(1)
        expect(page.get_by_label("Title")).to_have_value(title)
        _save(page, title)

        title = f"E2E stages no js {world.label}-{secrets.token_hex(2)}"
        _start(page, "/rankings/new/stages/", title, checked=False)
        stages = page.locator("[data-stage-row]")
        page.get_by_text("Add a stage", exact=True).click()
        page.get_by_role("button", name="Formula", exact=True).click()
        expect(stages).to_have_count(1)
        page.get_by_label("Formula", exact=True).fill("yards_per_play * 10")
        page.get_by_text("Add a stage", exact=True).click()
        page.get_by_role("button", name="Combine earlier stages").click()
        expect(stages).to_have_count(2)
        page.get_by_label("Stage", exact=True).select_option(index=1)
        page.get_by_label("Weight").fill("1")
        _save(page, title)
    finally:
        page.context.close()
