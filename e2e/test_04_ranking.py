"""A member builds a ranking from a template, shares it and exports it."""

import re
from collections.abc import Callable

from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit


def test_build_a_ranking(member_page: Page, world: World) -> None:
    """Start from a template, pick the sample season, preview and save."""
    page = member_page
    visit(page, "/rankings/new/")
    page.get_by_role("link", name="Balanced efficiency").click()
    page.wait_for_load_state("networkidle")
    title = f"E2E ranking {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season").select_option("2025")
    # The preview refreshes by itself after the form changes.
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")

    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
    expect(page.get_by_role("table")).to_be_visible()
    world.ranking_slug = page.url.rstrip("/").rsplit("/", 1)[-1]
    world.ranking_title = title
    visit(page, f"/r/{world.ranking_slug}/")


def test_another_member_can_open_the_link(
    new_visitor: Callable[[], Page], world: World
) -> None:
    """The unlisted ranking opens by its link for another member, read-only."""
    page = new_visitor()
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, f"/r/{world.ranking_slug}/")
    expect(
        page.get_by_role("heading", level=1, name=world.ranking_title)
    ).to_be_visible()
    assert world.friend
    expect(page.get_by_text(world.friend.display_name)).to_be_visible()
    # Editing belongs to the owner alone.
    expect(page.get_by_role("link", name="Edit this ranking")).to_have_count(0)
    expect(page.get_by_role("link", name="Make predictive model")).to_have_count(0)


def test_signed_out_visitors_are_sent_to_sign_in(
    new_visitor: Callable[[], Page], world: World
) -> None:
    """Rankings are for members: a stranger gets the sign-in page instead."""
    page = new_visitor()
    page.goto(f"/r/{world.ranking_slug}/")
    expect(page).to_have_url(re.compile(r"/accounts/login/"))
    page.goto(f"/rankings/{world.ranking_slug}/edit/")
    expect(page).to_have_url(re.compile(r"/accounts/login/"))


def test_export_csv(member_page: Page, world: World) -> None:
    """The ranking's CSV link downloads one row per team."""
    page = member_page
    visit(page, f"/r/{world.ranking_slug}/")
    with page.expect_download() as download_info:
        page.get_by_role("link", name="CSV").click()
    download = download_info.value
    assert download.suggested_filename.endswith(".csv")
    with open(download.path(), encoding="utf-8-sig") as handle:  # noqa: PTH123  # tiny file
        lines = [line for line in handle.read().splitlines() if line.strip()]
    assert len(lines) >= 4, lines
    assert "Birkdale College" in "\n".join(lines)


def test_reddit_post_page(member_page: Page, world: World) -> None:
    """The Reddit post export page renders."""
    visit(member_page, f"/r/{world.ranking_slug}/reddit/")
