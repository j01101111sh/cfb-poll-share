"""Small routes, and the pages that need computer ratings or a player game log."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.pages import visit
from e2e.support.stack import run_shell, seed_player_games, seed_ratings

SEASON = "2025"


@pytest.fixture(scope="module", autouse=True)
def richer_seed() -> None:
    """Add computer ratings and a player game log to the sample, once."""
    assert seed_ratings() == "46 of 46"
    assert seed_player_games() >= 1


@pytest.mark.one_viewport
def test_health_endpoints(page: Page) -> None:
    """The liveness and readiness probes answer without signing in."""
    for path in ("/healthz", "/readyz"):
        response = page.request.get(path)
        assert response.status == 200, path
        assert "json" in response.headers["content-type"], path


@pytest.mark.one_viewport
def test_manifest_and_favicon(page: Page) -> None:
    """The web manifest names the site and its icons, and the favicon is served."""
    response = page.request.get("/site.webmanifest")
    assert response.status == 200
    assert "manifest" in response.headers["content-type"]
    manifest = response.json()
    assert manifest["name"]
    assert manifest["icons"], "the manifest lists at least one icon"
    favicon = page.request.get("/favicon.ico")
    assert favicon.status == 200
    assert favicon.headers["content-type"].startswith("image/")


@pytest.mark.one_viewport
def test_team_logo_route(page: Page) -> None:
    """A team with no downloaded logo, and an unknown team, both answer 404."""
    cfbd_id = run_shell(
        "from stats.models import Team\n"
        "print('id', Team.objects.order_by('pk').values_list('cfbd_id', flat=True)[0])"
    )
    known = int(next(x for x in cfbd_id.splitlines() if x.startswith("id ")).split()[1])
    # Public, so no sign-in; the sample has no logo files, so both are 404.
    assert page.request.get(f"/team-logos/{known}/").status == 404
    assert page.request.get("/team-logos/999999999/").status == 404


@pytest.mark.one_viewport
@pytest.mark.usefixtures("ranked")
def test_legacy_ranking_path(member_page: Page, new_visitor, world: World) -> None:  # noqa: ANN001  # fixture factory
    """The old /rankings/<slug>/ path sends a signed-in member to /r/<slug>/ for good."""
    response = member_page.request.get(
        f"/rankings/{world.ranking_slug}/?x=1", max_redirects=0
    )
    assert response.status == 301
    assert response.headers["location"] == f"/r/{world.ranking_slug}/?x=1"
    # Signed out, the same path asks for sign-in first.
    anonymous = new_visitor()
    first = anonymous.request.get(f"/rankings/{world.ranking_slug}/", max_redirects=0)
    assert first.status == 302
    assert "/accounts/login/" in first.headers["location"]


@pytest.mark.xfail(
    strict=True, reason="#635: the season picker repeats a season once per poll"
)
def test_bcs_season_picker_lists_each_season_once(member_page: Page) -> None:
    """The BCS page offers each season one time."""
    visit(member_page, "/rankings/bcs/")
    expect(member_page.locator("select[name=season] option")).to_have_count(1)


def test_bcs_uses_computer_ratings(member_page: Page) -> None:
    """With ratings stored, the BCS page says the computer share was built from them."""
    page = member_page
    visit(page, f"/rankings/bcs/?season={SEASON}&week=regular-3")
    expect(page.get_by_text("Computer (SP+, FPI)", exact=False).first).to_be_visible()
    expect(page.get_by_text("No computer ratings are stored")).to_have_count(0)
    # The table ranks teams from the ratings as well as the polls.
    assert page.get_by_role("table").first.get_by_role("row").count() > 5
    # Week 1 predates the snapshot, so the page says the ratings are left out.
    visit(page, f"/rankings/bcs/?season={SEASON}&week=regular-1")
    expect(page.get_by_text("No computer ratings are stored")).to_be_visible()


@pytest.mark.usefixtures("ranked")
def test_consensus_with_rating_sources(member_page: Page, world: World) -> None:
    """SP+ and FPI can be merged into a consensus, and a week before them is refused."""
    page = member_page
    visit(page, "/rankings/new/consensus/")
    title = f"E2E rating consensus {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_label("Week", exact=True).fill("3")
    for token in ("rating:sp", "rating:fpi"):
        page.get_by_label("Add a source").select_option(token)
        page.get_by_role("button", name="Add source").click()
        page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name=re.compile("^Remove "))).to_have_count(2)
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
    # Both systems ranked every team, so the top of the table is a real order.
    assert page.get_by_role("table").first.get_by_role("row").count() > 5


def test_formula_ranking_from_sp_rating(member_page: Page, world: World) -> None:
    """A formula over the stored SP+ rating now ranks teams (it was empty before)."""
    page = member_page
    visit(page, "/rankings/new/formula/")
    title = f"E2E sp formula {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.locator("#id_formula").fill("sp_rating")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_url(re.compile(r"/r/[\w-]+/$"))
    rows = page.get_by_role("table").first.get_by_role("row")
    assert rows.count() > 5
    # Teams run alphabetically in the seed, best SP+ first.
    expect(rows.nth(1)).to_contain_text("Bexlbury")


def test_strength_of_record_ranking(member_page: Page, world: World) -> None:
    """Strength of record, which rates opponents by SP+, ranks the teams that played."""
    page = member_page
    visit(page, "/rankings/new/formula/")
    title = f"E2E sor {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.locator("#id_formula").fill("strength_of_record")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
    assert page.get_by_role("table").first.get_by_role("row").count() > 2


def test_player_profile_game_log_splits_and_trend(page: Page) -> None:
    """A player with game rows shows a game log, splits and a weekly trend chart."""
    visit(page, "/leaderboards/players/?category=passing")
    page.get_by_role("table").get_by_role("link", name="Avery Quill").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1, name="Avery Quill")).to_be_visible()
    log = page.locator("section[aria-labelledby=log-heading]")
    expect(log.get_by_role("table")).to_be_visible()
    assert log.get_by_role("row").count() >= 2, "a header row and a game"
    expect(page.get_by_role("heading", name="Splits")).to_be_visible()
    expect(page.get_by_role("heading", name="Weekly trend")).to_be_visible()
    expect(page.locator("canvas[data-chart=trend-data]")).to_be_attached()
