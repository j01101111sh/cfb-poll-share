"""Staff-only pages, invite revoking and changing a password."""

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

NEW_PASSWORD = "friend-changed-Pw9-passphrase"  # nosec B105  # throwaway test account


@pytest.mark.usefixtures("admin_ready")
def test_staff_open_the_ops_pages(page: Page) -> None:
    """The admin reaches the ops dashboard and the sync page."""
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, "/ops/")
    visit(page, "/ops/sync/")
    visit(page, "/ops/quality/")
    nav = page.get_by_role("navigation", name="Operations sections")
    expect(nav.get_by_role("link", name="Data quality")).to_have_attribute(
        "aria-current", "page"
    )


@pytest.mark.one_viewport
def test_ops_pages_are_hidden_from_everyone_else(
    member_page: Page, new_visitor: Callable[..., Page]
) -> None:
    """A member gets 404 (invisible, not denied); a stranger is sent to sign in."""
    for path in ("/ops/", "/ops/sync/"):
        assert member_page.request.get(path).status == 404, path
        stranger = new_visitor().request.get(path, max_redirects=0)
        assert stranger.status == 302, path
        assert "/accounts/login/" in stranger.headers["location"], path


@pytest.mark.usefixtures("admin_ready")
@pytest.mark.one_viewport
def test_revoked_invite_stops_working(
    page: Page, new_visitor: Callable[..., Page], world: World
) -> None:
    """The admin creates an invite, revokes it, and its link is refused."""
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, "/accounts/invites/")
    page.get_by_label("Note").fill(f"e2e revoke {world.label}")
    page.get_by_role("button", name="Create invite").click()
    link = page.locator("#invite-link").input_value()
    page.get_by_role("listitem").filter(
        has_text=f"e2e revoke {world.label}"
    ).get_by_role("button", name="Revoke").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("The invite was revoked.")).to_be_visible()

    # A revoked token gets the same 404 page as one that never existed.
    response = new_visitor().request.get(link.removeprefix(CONFIG.base_url))
    assert response.status == 404


def test_change_password_and_back(
    new_visitor: Callable[..., Page], friend: Member, world: World
) -> None:
    """The friend changes their password, signs in with it, and changes it back."""
    page = new_visitor()
    original = friend.password
    sign_in(page, friend.username, original)
    for old, new in ((original, NEW_PASSWORD), (NEW_PASSWORD, original)):
        visit(page, "/accounts/password/change/")
        page.get_by_label(re.compile(r"^Old password:?$")).fill(old)
        page.get_by_label(re.compile(r"^New password:?$")).fill(new)
        page.get_by_label(re.compile(r"^New password confirmation:?$")).fill(new)
        page.get_by_role("button", name="Change password").click()
        page.wait_for_load_state("networkidle")
        expect(page.get_by_text("Your password was changed.")).to_be_visible()
    # The original password still signs in, in a fresh browser.
    other = new_visitor()
    sign_in(other, friend.username, original)
    expect(other).not_to_have_url(re.compile(r"/accounts/login/"))
