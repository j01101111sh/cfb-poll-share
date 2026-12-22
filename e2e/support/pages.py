"""Small helpers for the actions the journey repeats."""

import re

from playwright.sync_api import Page, expect

from e2e.support.checks import assert_page_ok


def visit(page: Page, path: str) -> None:
    """Open ``path`` and run the checks every page must pass."""
    response = page.goto(path)
    assert response is not None
    assert response.ok, f"{path} answered {response.status}"
    assert_page_ok(page)


def sign_in(page: Page, username: str, password: str) -> None:
    """Sign in through the login form and wait for the account menu."""
    visit(page, "/accounts/login/")
    page.get_by_label("Username").fill(username)
    page.get_by_label(re.compile(r"^Password:?$")).fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_load_state("networkidle")
    expect(page).not_to_have_url(re.compile(r"/accounts/login/"))


def open_more_menu(page: Page) -> None:
    """Open the "More" menu on a ranking page so its actions can be clicked."""
    page.get_by_text("More", exact=True).click()


def builder_step(page: Page, name: str) -> None:
    """Show one step of the stat builder: "Basics", "Stats", "Games" or "Review"."""
    steps = page.get_by_role("navigation", name="Builder steps")
    steps.get_by_role("link", name=re.compile(rf"^\d\. {name}")).click()


def builder_template(page: Page, title: str) -> None:
    """Start the stat builder over from a template; it opens on the Stats step."""
    builder_step(page, "Stats")
    page.get_by_role("link", name="Templates", exact=True).click()
    page.get_by_role("link", name=title).click()
    page.wait_for_load_state("networkidle")
