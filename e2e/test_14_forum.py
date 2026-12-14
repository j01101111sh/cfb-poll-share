"""The forum: browse, post, reply, edit, report, moderate and search."""

import re
import secrets
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import age_account, create_member
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

OPENING = "Opening words about the sample season."
REPLY = "A reply with a second opinion."
EDITED = "Opening words, edited after a rethink."


@pytest.fixture
def poster(friend: Member) -> Member:
    """The friend, made old enough to post (the forum holds new accounts back)."""
    age_account(friend.username)
    return friend


@pytest.fixture
def thread_title(world: World) -> str:
    """The title the module's thread uses, the same in every test of the pass."""
    return f"E2E forum thread {world.label}"


def _thread_path(page: Page) -> str:
    """Return the path of the thread the page is on."""
    return re.sub(r"^https?://[^/]+", "", page.url)


def _make_thread(page: Page, title: str, world: World) -> None:
    """Start the module's thread in General, unless an earlier test did."""
    if world.notes.get("forum_thread"):
        return
    visit(page, "/forum/c/general/new/")
    page.get_by_label("Title").fill(title)
    page.get_by_label("Message").fill(OPENING)
    page.get_by_role("button", name="Post thread").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/forum/t/[\w-]+/$"))
    world.notes["forum_thread"] = _thread_path(page)


def test_index_and_category_open(member_page: Page) -> None:
    """The forum home lists the seeded categories and General opens."""
    page = member_page
    visit(page, "/forum/")
    expect(page.get_by_role("heading", level=1, name="Forum")).to_be_visible()
    page.get_by_role("link", name="General", exact=True).first.click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/forum/c/general/$"))
    expect(page.get_by_role("heading", level=1, name="General")).to_be_visible()
    expect(page.get_by_role("link", name="New thread")).to_be_visible()


def test_member_starts_a_thread_replies_and_edits(
    member_page: Page, poster: Member, thread_title: str, world: World
) -> None:
    """A member posts a thread, replies to it and edits the opening post."""
    page = member_page
    _make_thread(page, thread_title, world)
    expect(page.get_by_role("heading", level=1, name=thread_title)).to_be_visible()
    expect(page.get_by_text(OPENING)).to_be_visible()

    page.get_by_label("Your reply").fill(REPLY)
    page.get_by_role("button", name="Post reply").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text(REPLY)).to_be_visible()

    # The opening post is first in the list, so its Edit link is the first.
    page.get_by_role("link", name="Edit").first.click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1, name="Edit your post")).to_be_visible()
    page.get_by_label("Your post").fill(EDITED)
    page.get_by_role("button", name="Save changes").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Post updated.")).to_be_visible()
    expect(page.get_by_text(EDITED)).to_be_visible()
    expect(page.get_by_text("edited", exact=False).first).to_be_visible()
    # Authors cannot see the history; it is for staff (checked below).
    expect(page.get_by_role("link", name="history")).to_have_count(0)


def test_forum_search_finds_the_thread(
    member_page: Page, poster: Member, thread_title: str, world: World
) -> None:
    """Searching for a word of the title finds the new thread."""
    _make_thread(member_page, thread_title, world)
    page = member_page
    visit(page, "/forum/")
    page.get_by_label("Search threads and posts").fill(world.label)
    page.get_by_role("button", name="Search").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/forum/search/\?q="))
    expect(page.get_by_role("link", name=thread_title)).to_be_visible()


@pytest.mark.one_viewport
def test_anonymous_visitors_are_sent_to_sign_in(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """Every forum page asks a signed-out visitor to sign in first."""
    page = new_visitor()
    for path in ("/forum/", "/forum/c/general/", "/forum/c/general/new/"):
        page.goto(path)
        page.wait_for_load_state("networkidle")
        expect(page).to_have_url(re.compile(r"/accounts/login/\?next="))


def test_member_reports_and_staff_moderate(
    new_visitor: Callable[..., Page],
    poster: Member,
    thread_title: str,
    world: World,
    page: Page,
) -> None:
    """A second member reports the post; staff see it, hide it, lock the thread."""
    sign_in(page, poster.username, poster.password)
    _make_thread(page, thread_title, world)
    thread = world.notes["forum_thread"]

    reader_name = f"reader-{world.label}-{secrets.token_hex(2)}"
    reader_password = create_member(reader_name, f"Reader {world.label}")
    age_account(reader_name)
    reader = new_visitor()
    sign_in(reader, reader_name, reader_password)
    visit(reader, thread)
    reader.get_by_role("link", name="Report").first.click()
    reader.wait_for_load_state("networkidle")
    expect(reader.get_by_role("heading", level=1, name="Report a post")).to_be_visible()
    reader.get_by_label("Reason").select_option("spam")
    reader.get_by_label("Details (optional)").fill("Looks like an advert")
    reader.get_by_role("button", name="Send report").click()
    reader.wait_for_load_state("networkidle")
    expect(reader.get_by_text("Thanks. Staff will take a look.")).to_be_visible()

    staff = new_visitor()
    sign_in(staff, CONFIG.admin_username, CONFIG.admin_password)
    visit(staff, "/forum/reports/")
    expect(staff.get_by_text("Looks like an advert")).to_be_visible()
    # The report's link back names the thread; hide the reported post from it.
    item = staff.get_by_role("listitem").filter(has_text="Looks like an advert")
    item.get_by_role("button", name="Hide post").click()
    staff.wait_for_load_state("networkidle")
    expect(staff.get_by_text("Post hidden.")).to_be_visible()
    expect(staff.get_by_text("Hidden from members")).to_be_visible()
    # Members now see the removal notice instead of the text.
    visit(reader, thread)
    expect(reader.get_by_text("This post was removed by staff.")).to_be_visible()

    staff.get_by_role("button", name="Restore", exact=True).click()
    staff.wait_for_load_state("networkidle")
    expect(staff.get_by_text("Post restored.")).to_be_visible()

    # Lock: the reply form goes away for members, unlock brings it back.
    staff.get_by_role("button", name="Lock", exact=True).click()
    staff.wait_for_load_state("networkidle")
    expect(staff.get_by_text("Thread locked.")).to_be_visible()
    visit(reader, thread)
    expect(reader.get_by_role("button", name="Post reply")).to_have_count(0)
    staff.get_by_role("button", name="Unlock").click()
    staff.wait_for_load_state("networkidle")
    expect(staff.get_by_text("Thread unlocked.")).to_be_visible()
    visit(reader, thread)
    expect(reader.get_by_role("button", name="Post reply")).to_be_visible()

    # Staff open the history of the edited opening post.
    staff.get_by_role("link", name="history").click()
    staff.wait_for_load_state("networkidle")
    expect(staff.get_by_role("heading", level=1, name="Post history")).to_be_visible()
    expect(staff.get_by_text(OPENING)).to_be_visible()
    expect(staff.get_by_text(EDITED)).to_be_visible()


@pytest.mark.one_viewport
def test_report_queue_is_hidden_from_members(member_page: Page) -> None:
    """Only staff may open the queue; a member is refused with 403."""
    assert member_page.request.get("/forum/reports/").status == 403
