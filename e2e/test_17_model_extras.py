"""Model pages beyond the scorecard: projection, slate, images, backtest, comments."""

import re
import secrets
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.accounts import create_member
from e2e.support.pages import sign_in, visit
from e2e.support.stack import seed_graded_picks


@pytest.fixture
def graded(modelled: None, world: World) -> None:
    """Lock the member's model and grade three picks, unless an earlier test did."""
    if not world.notes.get("graded"):
        assert world.model_slug is not None
        assert seed_graded_picks(world.model_slug) == 3
        world.notes["graded"] = True


def _second_member(new_visitor: Callable[..., Page], world: World, prefix: str) -> Page:
    """Return a page signed in as a new member who does not own anything."""
    username = f"{prefix}-{world.label}-{secrets.token_hex(2)}"
    password = create_member(username, f"{prefix} {world.label}")
    page = new_visitor()
    sign_in(page, username, password)
    return page


@pytest.mark.usefixtures("modelled")
def test_projection_page_without_season_data(member_page: Page, world: World) -> None:
    """The owner opens the projection page and is told an unsynced season has nothing to project."""
    page = member_page
    visit(page, f"/models/{world.model_slug}/projection/")
    expect(
        page.get_by_role("heading", level=1, name="Rest-of-season projection")
    ).to_be_visible()
    expect(page.get_by_text("This is a projection, not a pick.")).to_be_visible()
    # The page projects the calendar's current season and the sample season is
    # 2025, so there is nothing to project: say so instead of offering a button
    # whose task would fail (#619).
    expect(page.get_by_text("so there is nothing to project")).to_be_visible()
    expect(page.get_by_role("button", name="Recompute projection")).to_have_count(0)


def test_weekly_slate_opens(member_page: Page) -> None:
    """The slate for week 1 lists the week's game, and "this week" redirects to one."""
    page = member_page
    visit(page, "/predictions/week/1/")
    expect(page.get_by_role("heading", level=1, name="Week 1 slate")).to_be_visible()
    expect(page.get_by_text("Sarkmoor at Vornville Polytechnic")).to_be_visible()
    visit(page, "/predictions/week/")
    expect(page).to_have_url(re.compile(r"/predictions/week/\d+/"))


def _assert_share_panel(page: Page, path: str) -> None:
    """Open ``path`` and check its share panel shows a real SVG picture."""
    visit(page, path)
    panel = page.locator("[data-share-image]")
    expect(panel).to_be_visible()
    preview = panel.locator("[data-share-image-preview]")
    expect(preview).to_be_visible()
    # The browser decoded it: a broken image has no natural width.
    assert preview.evaluate("el => el.complete && el.naturalWidth > 0")
    src = preview.get_attribute("src")
    assert src is not None
    response = page.request.get(src)
    assert response.status == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.text().lstrip().startswith(("<svg", "<?xml"))
    download = page.request.get(src + ("&" if "?" in src else "?") + "download=1")
    assert "attachment" in download.headers.get("content-disposition", "")
    # The PNG button draws the SVG on a canvas in the browser and saves it.
    with page.expect_download() as info:
        panel.get_by_role("button", name="Download PNG").click()
    assert info.value.suggested_filename.endswith(".png")


@pytest.mark.usefixtures("ranked")
def test_ranking_share_image(member_page: Page, world: World) -> None:
    """The ranking page's share panel shows a picture that is really an SVG."""
    _assert_share_panel(member_page, f"/r/{world.ranking_slug}/")


@pytest.mark.usefixtures("graded")
def test_model_share_image(member_page: Page, world: World) -> None:
    """The scorecard's share panel (a locked model with graded games) works too."""
    _assert_share_panel(member_page, f"/models/{world.model_slug}/")


@pytest.mark.one_viewport
@pytest.mark.usefixtures("modelled")
def test_share_images_need_sign_in(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """A signed-out visitor does not get the picture."""
    page = new_visitor()
    for path in (
        f"/r/{world.ranking_slug}/image/",
        f"/models/{world.model_slug}/image/",
    ):
        response = page.request.get(path, max_redirects=0)
        assert response.status in (302, 404), (path, response.status)


@pytest.mark.usefixtures("ranked")
def test_web_backtest_runs_and_reports(member_page: Page, world: World) -> None:
    """The owner backtests a ranking on a past season and reads the finished report."""
    page = member_page
    visit(page, f"/r/{world.ranking_slug}/?tab=tools")
    expect(
        page.get_by_role("heading", name="Backtest on a past season")
    ).to_be_visible()
    page.get_by_label("Season to backtest").fill("2025")
    page.get_by_role("button", name="Run backtest").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/[\w-]+/backtests/"))
    expect(
        page.get_by_role("heading", level=1, name="Backtest of the 2025 season")
    ).to_be_visible()
    # The page refreshes itself (htmx) while the task runs, then shows the
    # report. The sample is one season, so there is no earlier history to fit
    # on and the report says so; the numbers themselves are unit-tested.
    expect(page.get_by_text("Straight up", exact=True)).to_be_visible(timeout=120_000)
    expect(page.get_by_text("Brier score")).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)
    expect(
        page.get_by_text("Historical backtest, not on the leaderboard")
    ).to_be_visible()


@pytest.mark.one_viewport
@pytest.mark.usefixtures("ranked")
def test_backtest_is_owner_only(new_visitor: Callable[..., Page], world: World) -> None:
    """Another member cannot start a backtest on someone else's ranking."""
    other = _second_member(new_visitor, world, "bt")
    response = other.request.post(
        f"/rankings/{world.ranking_slug}/backtest/",
        form={"season": "2025"},
        headers={"X-CSRFToken": _csrf(other)},
    )
    assert response.status == 403


def _csrf(page: Page) -> str:
    """Return the page context's CSRF cookie, for a direct POST."""
    cookies = {c["name"]: c["value"] for c in page.context.cookies()}
    return cookies["csrftoken"]


@pytest.mark.usefixtures("modelled")
def test_model_comments_post_reply_and_moderate(
    member_page: Page, new_visitor: Callable[..., Page], world: World
) -> None:
    """Another member comments; the owner replies, hides, shows and deletes it."""
    comment = f"Nice model {secrets.token_hex(2)}"
    reader = _second_member(new_visitor, world, "commenter")
    visit(reader, f"/models/{world.model_slug}/?tab=activity")
    expect(reader.get_by_role("heading", name="Comments")).to_be_visible()
    reader.get_by_label("Add a comment").fill(comment)
    reader.get_by_role("button", name="Post comment").click()
    reader.wait_for_load_state("networkidle")
    expect(reader.get_by_text(comment)).to_be_visible()
    # A commenter has no moderation rights.
    expect(reader.get_by_role("button", name="Hide")).to_have_count(0)
    expect(reader.get_by_role("button", name="Turn comments off")).to_have_count(0)

    owner = member_page
    visit(owner, f"/models/{world.model_slug}/?tab=activity")
    expect(owner.get_by_text(comment)).to_be_visible()
    owner.get_by_text("Reply", exact=True).first.click()
    owner.get_by_label("Your reply").fill("Thanks, v2 is coming.")
    owner.get_by_role("button", name="Post reply").click()
    owner.wait_for_load_state("networkidle")
    expect(owner.get_by_text("Thanks, v2 is coming.")).to_be_visible()

    # Report one, then hide it: the reader no longer sees the text.
    owner.get_by_role("button", name="Hide").first.click()
    owner.wait_for_load_state("networkidle")
    expect(owner.get_by_text("Hidden", exact=True)).to_be_visible()
    visit(reader, f"/models/{world.model_slug}/?tab=activity")
    expect(reader.get_by_text(comment)).to_have_count(0)
    owner.get_by_role("button", name="Show again").click()
    owner.wait_for_load_state("networkidle")
    visit(reader, f"/models/{world.model_slug}/?tab=activity")
    expect(reader.get_by_text(comment)).to_be_visible()

    # The reader reports it; the owner sees the count.
    reader.get_by_role("button", name="Report").first.click()
    reader.wait_for_load_state("networkidle")
    visit(owner, f"/models/{world.model_slug}/?tab=activity")
    expect(owner.get_by_text("1 report")).to_be_visible()

    # Delete removes it with its reply.
    owner.get_by_role("button", name="Delete").first.click()
    owner.wait_for_load_state("networkidle")
    expect(owner.get_by_text(comment)).to_have_count(0)
    expect(owner.get_by_text("Thanks, v2 is coming.")).to_have_count(0)


@pytest.mark.usefixtures("modelled")
def test_owner_turns_comments_off_and_on(
    member_page: Page, new_visitor: Callable[..., Page], world: World
) -> None:
    """With comments off, other members see no form; turning them on restores it."""
    owner = member_page
    visit(owner, f"/models/{world.model_slug}/?tab=activity")
    owner.get_by_role("button", name="Turn comments off").click()
    owner.wait_for_load_state("networkidle")
    reader = _second_member(new_visitor, world, "quiet")
    visit(reader, f"/models/{world.model_slug}/?tab=activity")
    expect(
        reader.get_by_text("Comments are turned off for this model.")
    ).to_be_visible()
    expect(reader.get_by_label("Add a comment")).to_have_count(0)
    owner.get_by_role("button", name="Turn comments on").click()
    owner.wait_for_load_state("networkidle")
    visit(reader, f"/models/{world.model_slug}/?tab=activity")
    expect(reader.get_by_label("Add a comment")).to_be_visible()


@pytest.mark.one_viewport
@pytest.mark.usefixtures("modelled")
def test_comments_need_sign_in(new_visitor: Callable[..., Page], world: World) -> None:
    """A signed-out visitor cannot post a comment."""
    response = new_visitor().request.post(
        f"/models/{world.model_slug}/comments/", form={"body": "hi"}, max_redirects=0
    )
    assert response.status in (302, 403, 404)
