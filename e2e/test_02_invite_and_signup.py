"""The admin invites a friend, and the friend signs up from the link."""

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import FRIEND_PASSWORD
from e2e.support.checks import assert_page_ok
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

PASSWORD = re.compile(r"^Password:?$")


@pytest.mark.usefixtures("admin_ready")
def test_admin_creates_an_invite(page: Page, world: World) -> None:
    """The invite link is built from the base URL and shown once, after creating."""
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, "/accounts/invites/")
    page.get_by_label("Note").fill(f"e2e {world.label}")
    page.get_by_role("button", name="Create invite").click()

    link = page.locator("#invite-link")
    expect(link).to_be_visible()
    url = link.input_value()
    assert url.startswith(f"{CONFIG.base_url}/accounts/invite/")
    world.invite_url = url
    # The page that shows the link must pass the same checks as any other.
    assert_page_ok(page)


def test_friend_signs_up_from_the_invite(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """A signed-out visitor opens the link, signs up and is signed in."""
    assert world.invite_url is not None, "the invite test runs first"
    page = new_visitor()
    username = f"friend-{world.label}"
    visit(page, world.invite_url.removeprefix(CONFIG.base_url))
    page.get_by_label("Username").fill(username)
    display_name = f"Friend {world.label}"
    page.get_by_label("Display name").fill(display_name)
    page.get_by_label(PASSWORD).fill(FRIEND_PASSWORD)
    page.get_by_label("Password again").fill(FRIEND_PASSWORD)
    page.get_by_role("button", name=re.compile("sign up|create", re.I)).click()
    page.wait_for_load_state("networkidle")
    visit(page, "/accounts/profile/")
    expect(page.get_by_text(username).first).to_be_visible()
    world.friend = Member(
        username=username, password=FRIEND_PASSWORD, display_name=display_name
    )
