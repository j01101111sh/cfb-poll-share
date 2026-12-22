"""Comparing rankings, forking another member's ranking, and the Group Poll."""

import re
import secrets
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import create_member
from e2e.support.journey import build_ranking
from e2e.support.pages import builder_step, sign_in, visit
from e2e.support.stack import run_shell

# A poll week is built once, so a release left by an earlier pass (or run) would
# not hold this pass's ballot. Clear the sample season's releases, then build.
PUBLISH_CODE = """
from rankings.models import GroupPollRelease
from rankings.services.group_poll import publish_due_releases

GroupPollRelease.objects.filter(season_id=2025).delete()
print("built", len(publish_due_releases()))
"""


@pytest.fixture
def second_ranking(member_page: Page, ranked: None, world: World) -> str:
    """Build a second ranking for the friend and return its link name."""
    if "second_ranking" not in world.notes:
        other = World(label=f"{world.label}-b")
        build_ranking(member_page, other)
        assert other.ranking_slug is not None
        world.notes["second_ranking"] = other.ranking_slug
    return str(world.notes["second_ranking"])


def test_compare_two_rankings(
    member_page: Page, world: World, second_ranking: str
) -> None:
    """Two rankings side by side: agreement, the biggest gaps and a rank-by-week chart."""
    page = member_page
    visit(page, "/rankings/compare/")
    page.locator("input[name=a]").fill(str(world.ranking_slug))
    page.locator("input[name=b]").fill(second_ranking)
    page.get_by_role("button", name="Compare").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/compare/\?"))
    expect(page.get_by_role("heading", name="How much they agree")).to_be_visible()
    expect(page.get_by_text("Spearman")).to_be_visible()
    expect(page.get_by_role("heading", name="Biggest gaps")).to_be_visible()
    # The trajectory chart only runs when asked.
    page.get_by_role("button", name="Show trajectory").click()
    page.wait_for_load_state("networkidle")
    canvas = page.locator("canvas[data-chart='compare-trajectory-data']")
    expect(canvas).to_be_visible()
    expect(canvas).to_have_attribute("width", re.compile(r"^[1-9]\d*$"))


def test_compare_names_a_missing_ranking(member_page: Page, world: World) -> None:
    """A link name nobody has is reported on the page, not as an error."""
    page = member_page
    visit(page, f"/rankings/compare/?a={world.ranking_slug}&b=nosuchranking")
    expect(
        page.get_by_text("No ranking has the link name given for ranking")
    ).to_be_visible()


@pytest.mark.usefixtures("ranked")
def test_fork_another_members_ranking_and_edit_the_copy(
    new_visitor: Callable[..., Page], world: World
) -> None:
    """A second member forks the friend's ranking, retitles the copy and saves it."""
    username = f"forker-{world.label}-{secrets.token_hex(2)}"
    password = create_member(username, f"Forker {world.label}")
    page = new_visitor()
    sign_in(page, username, password)
    visit(page, f"/r/{world.ranking_slug}/")
    page.get_by_role("button", name="Fork this ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    assert world.ranking_slug is not None
    assert world.ranking_slug not in page.url
    expect(page.get_by_text("Forked from")).to_be_visible()
    expect(page.get_by_role("link", name=str(world.ranking_title))).to_be_visible()
    copy_path = re.sub(r"^https?://[^/]+", "", page.url)

    # The copy belongs to the forker, so they can edit it.
    page.get_by_role("link", name="Edit this ranking").click()
    page.wait_for_load_state("networkidle")
    retitled = f"Forked and tuned {secrets.token_hex(2)}"
    page.get_by_label("Title").fill(retitled)
    builder_step(page, "Review")
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    page.get_by_role("button", name="Save ranking").click()
    # Saving redirects to the ranking page; wait for it before reopening.
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    visit(page, copy_path)
    expect(page.get_by_role("heading", level=1, name=retitled)).to_be_visible()

    # The original is untouched, and the forker cannot edit it.
    visit(page, f"/r/{world.ranking_slug}/")
    expect(
        page.get_by_role("heading", level=1, name=str(world.ranking_title))
    ).to_be_visible()
    expect(page.get_by_role("link", name="Edit this ranking")).to_have_count(0)


def _cast_ballot(page: Page, ranking_title: str) -> None:
    """Choose ``ranking_title`` as the 2025 ballot."""
    visit(page, "/group-poll/ballot/?season=2025")
    expect(
        page.get_by_role("heading", level=1, name="Your ballot for 2025")
    ).to_be_visible()
    page.get_by_label(ranking_title, exact=True).check()
    page.get_by_role("button", name="Save ballot").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Ballot saved.")).to_be_visible()


@pytest.mark.usefixtures("ranked")
def test_group_poll_from_a_ballot(
    member_page: Page, friend: Member, world: World
) -> None:
    """A ballot becomes a poll once the sweep runs; the poll and its post render."""
    page = member_page
    assert world.ranking_title is not None
    _cast_ballot(page, world.ranking_title)

    # An hourly job builds the poll; run the same step now.
    output = run_shell(PUBLISH_CODE)
    assert "built 1" in output, output

    visit(page, "/group-poll/?season=2025")
    expect(
        page.get_by_role("heading", level=1, name=re.compile("Group Poll"))
    ).to_be_visible()
    expect(page.get_by_role("table")).to_be_visible()
    # The voters list names the member and the ranking they voted with.
    expect(page.get_by_text(world.ranking_title)).to_be_visible()

    page.get_by_role("link", name="Reddit and Discord post").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1, name="Group Poll post")).to_be_visible()
    post = page.get_by_label("Post text")
    expect(post).to_contain_text("|")
    page.get_by_role("link", name="Discord").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_label("Post text")).not_to_contain_text("|---")


@pytest.mark.usefixtures("ranked")
def test_ballot_can_be_withdrawn(member_page: Page, world: World) -> None:
    """Choosing "No ballot" clears the ballot."""
    page = member_page
    assert world.ranking_title is not None
    _cast_ballot(page, world.ranking_title)
    page.get_by_label("No ballot").check()
    page.get_by_role("button", name="Save ballot").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Ballot cleared.")).to_be_visible()
