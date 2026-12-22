"""Account pages beyond the password change, and the notifications inbox."""

import re
import secrets
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import age_account, create_member
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

RESET_PASSWORD = "reset-by-staff-Wn3-passphrase"  # nosec B105  # throwaway test account


def _throwaway(world: World, prefix: str) -> Member:
    """Create a member only this test uses, so changing or deleting it is safe."""
    username = f"{prefix}-{world.label}-{secrets.token_hex(2)}"
    display_name = f"{prefix} {world.label}"
    return Member(username, create_member(username, display_name), display_name)


def _open_account_menu(page: Page, member_name: str) -> None:
    """Open the account drawer (the button shows the member's name)."""
    page.get_by_role("button", name=re.compile(re.escape(member_name[:12]))).click()


@pytest.mark.usefixtures("admin_ready")
def test_staff_reset_link_sets_a_new_password(
    page: Page, new_visitor: Callable[..., Page], world: World
) -> None:
    """Staff make a reset link in the admin; the member uses it once and signs in."""
    target = _throwaway(world, "resetme")
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    page.goto("/admin/accounts/user/")
    row = page.locator("tr", has_text=target.username)
    row.get_by_role("checkbox").check()
    page.locator("select[name=action]").select_option(
        label="Create a password reset link (for one user)"
    )
    page.get_by_role("button", name="Run").click()
    page.wait_for_load_state("networkidle")
    message = page.locator(".messagelist").inner_text()
    match = re.search(r"https?://[^\s]+/accounts/reset/[^\s/]+/", message)
    assert match is not None, message
    link = match.group(0).removeprefix(CONFIG.base_url)

    member = new_visitor()
    visit(member, link)
    expect(
        member.get_by_role("heading", level=1, name="Choose a new password")
    ).to_be_visible()
    member.get_by_label(re.compile(r"^New password:?$")).fill(RESET_PASSWORD)
    member.get_by_label(re.compile(r"^New password confirmation:?$")).fill(
        RESET_PASSWORD
    )
    member.get_by_role("button", name="Set password").click()
    member.wait_for_load_state("networkidle")
    sign_in(member, target.username, RESET_PASSWORD)
    expect(member).not_to_have_url(re.compile(r"/accounts/login/"))

    # The link works once; a second visit is refused.
    # (A request, not a page visit: the 404 would log a console error.)
    refused = new_visitor().request.get(link)
    assert refused.status == 404
    assert "This link no longer works" in refused.text()
    # The old password no longer signs in.
    stale = new_visitor()
    stale.goto("/accounts/login/")
    stale.get_by_label("Username").fill(target.username)
    stale.get_by_label(re.compile(r"^Password:?$")).fill(target.password)
    stale.get_by_role("button", name="Sign in").click()
    stale.wait_for_load_state("networkidle")
    expect(stale).to_have_url(re.compile(r"/accounts/login/"))


@pytest.mark.one_viewport
def test_self_service_reset_is_off_without_email(
    new_visitor: Callable[..., Page], admin_ready: None
) -> None:
    """With no EMAIL_URL the request-a-reset page does not exist (staff make links)."""
    assert new_visitor().request.get("/accounts/password/reset/").status == 404


def test_profile_edit(member_page: Page, friend: Member) -> None:
    """The member changes their display name and the account menu shows it."""
    page = member_page
    visit(page, "/accounts/profile/")
    new_name = f"Renamed {secrets.token_hex(2)}"
    page.get_by_label("Display name").fill(new_name)
    page.get_by_role("button", name="Save profile").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Your profile was saved.")).to_be_visible()
    expect(page.get_by_label("Display name")).to_have_value(new_name)
    # Put it back so later tests that look for the friend's name still find it.
    page.get_by_label("Display name").fill(friend.display_name)
    page.get_by_role("button", name="Save profile").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Your profile was saved.")).to_be_visible()


def test_sign_out(new_visitor: Callable[..., Page], friend: Member) -> None:
    """Signing out returns to a signed-out page, and a member page then asks to sign in."""
    page = new_visitor()
    sign_in(page, friend.username, friend.password)
    _open_account_menu(page, friend.display_name)
    page.get_by_role("button", name="Sign out").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("You are signed out.")).to_be_visible()
    page.goto("/rankings/new/")
    expect(page).to_have_url(re.compile(r"/accounts/login/\?next="))


def test_delete_account(new_visitor: Callable[..., Page], world: World) -> None:
    """A member deletes their account and can no longer sign in."""
    member = _throwaway(world, "deleteme")
    page = new_visitor()
    sign_in(page, member.username, member.password)
    visit(page, "/accounts/profile/delete/")
    page.get_by_label("Current password").fill(member.password)
    page.get_by_role("button", name="Delete my account").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Your account was deleted.")).to_be_visible()

    other = new_visitor()
    other.goto("/accounts/login/")
    other.get_by_label("Username").fill(member.username)
    other.get_by_label(re.compile(r"^Password:?$")).fill(member.password)
    other.get_by_role("button", name="Sign in").click()
    other.wait_for_load_state("networkidle")
    expect(other).to_have_url(re.compile(r"/accounts/login/"))


def test_delete_account_needs_the_right_password(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """A wrong password keeps the account."""
    member = _throwaway(world, "keepme")
    page = new_visitor()
    sign_in(page, member.username, member.password)
    visit(page, "/accounts/profile/delete/")
    page.get_by_label("Current password").fill("not-the-password")
    page.get_by_role("button", name="Delete my account").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Your account was deleted.")).to_have_count(0)
    visit(page, "/accounts/profile/")


def test_notification_arrives_and_is_read(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """A reply to a member's thread lands in their inbox; Open marks it read."""
    author = _throwaway(world, "author")
    age_account(author.username)
    replier = _throwaway(world, "replier")
    age_account(replier.username)
    title = f"Notify thread {secrets.token_hex(3)}"

    writer = new_visitor()
    sign_in(writer, author.username, author.password)
    visit(writer, "/forum/c/general/new/")
    writer.get_by_label("Title").fill(title)
    writer.get_by_label("Message").fill("Anyone out there?")
    writer.get_by_role("button", name="Post thread").click()
    writer.wait_for_load_state("networkidle")
    thread = re.sub(r"^https?://[^/]+", "", writer.url)

    visit(writer, "/accounts/notifications/")
    expect(writer.get_by_text("You have no notifications.")).to_be_visible()

    other = new_visitor()
    sign_in(other, replier.username, replier.password)
    visit(other, thread)
    other.get_by_label("Your reply").fill("Yes, right here.")
    other.get_by_role("button", name="Post reply").click()
    other.wait_for_load_state("networkidle")

    visit(writer, "/accounts/notifications/")
    expect(writer.get_by_text(f'replied to "{title}"')).to_be_visible()
    expect(writer.get_by_text("(new)")).to_be_visible()
    # The bell in the header counts it.
    expect(
        writer.get_by_role("link", name=re.compile(r"Notifications, 1 unread"))
    ).to_be_visible()
    writer.get_by_role("button", name="Open", exact=True).click()
    writer.wait_for_load_state("networkidle")
    expect(writer).to_have_url(re.compile(r"/forum/t/"))
    visit(writer, "/accounts/notifications/")
    expect(writer.get_by_text("(new)")).to_have_count(0)
    filters = writer.get_by_role("navigation", name="Filter notifications")
    filters.get_by_role("link", name="Staff").click()
    expect(writer.get_by_text("You have no staff notifications.")).to_be_visible()
    filters.get_by_role("link", name="Member").click()
    expect(writer.get_by_text(f'replied to "{title}"')).to_be_visible()

    # Delete all covers what the filter lists, asks first; Cancel keeps everything.
    writer.get_by_text("Delete all", exact=True).click()
    writer.get_by_role("link", name="Cancel").click()
    expect(writer.get_by_text(f'replied to "{title}"')).to_be_visible()
    writer.get_by_text("Delete all", exact=True).click()
    writer.get_by_role("button", name="Yes, delete all").click()
    expect(writer.get_by_text("Deleted 1 notification.")).to_be_visible()
    expect(writer.get_by_text("You have no notifications.")).to_be_visible()


def test_notification_preferences_save(member_page: Page) -> None:
    """Turning a kind off is saved and shown again on the next visit."""
    page = member_page
    visit(page, "/accounts/notifications/settings/")
    box = page.get_by_label("Reply to your forum thread")
    expect(box).to_be_checked()
    box.uncheck()
    page.get_by_role("button", name="Save settings").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Your notification settings were saved.")).to_be_visible()
    visit(page, "/accounts/notifications/settings/")
    expect(page.get_by_label("Reply to your forum thread")).not_to_be_checked()
    # Turn it back on so the account is left as it was found.
    page.get_by_label("Reply to your forum thread").check()
    page.get_by_role("button", name="Save settings").click()
    page.wait_for_load_state("networkidle")
