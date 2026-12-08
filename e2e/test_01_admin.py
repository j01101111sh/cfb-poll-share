"""First run: claim the admin account with the one-time setup token."""

import re

import httpx
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit
from e2e.support.stack import read_setup_token


def _setup_is_open() -> bool:
    """Return True while the stack still has no admin (``/setup/`` answers 200)."""
    return (
        httpx.get(f"{CONFIG.base_url}/setup/", follow_redirects=False).status_code
        == 200
    )


def test_claim_the_admin(page: Page, world: World) -> None:
    """A fresh stack sends everyone to /setup/, where the token claims the admin.

    The second viewport pass finds the admin already claimed, so it checks that
    /setup/ is gone and signs in instead.
    """
    if not _setup_is_open():
        assert (
            httpx.get(f"{CONFIG.base_url}/setup/", follow_redirects=False).status_code
            == 404
        )
        sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
        return

    page.goto("/")
    expect(page).to_have_url(re.compile(r"/setup/$"))
    visit(page, "/setup/")

    # A wrong token is refused and nothing is created.
    page.get_by_label("Setup token").fill("not-the-token")
    page.get_by_label("Admin username").fill(CONFIG.admin_username)
    page.get_by_label(re.compile(r"^Password:?$")).fill(CONFIG.admin_password)
    page.get_by_label("Password again").fill(CONFIG.admin_password)
    page.get_by_role("button", name="Create admin").click()
    expect(page.get_by_role("alert")).to_be_visible()

    page.get_by_label("Setup token").fill(read_setup_token())
    page.get_by_label(re.compile(r"^Password:?$")).fill(CONFIG.admin_password)
    page.get_by_label("Password again").fill(CONFIG.admin_password)
    page.get_by_role("button", name="Create admin").click()
    page.wait_for_load_state("networkidle")

    # Claimed: the page is gone and the admin is signed in.
    expect(page).not_to_have_url(re.compile(r"/setup/"))
    assert not _setup_is_open()
    visit(page, "/accounts/profile/")
    expect(page.get_by_text(CONFIG.admin_username).first).to_be_visible()
