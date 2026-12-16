"""Later ranking options, the team page medians and opponent filter, simulation."""

import re
import secrets

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.pages import visit
from e2e.support.stack import seed_box_scores

SEASON = "2025"


@pytest.fixture(scope="module", autouse=True)
def box_scores(seeded_stack: None) -> None:
    """Give the sample per-game box scores, which the game-based options read."""
    assert seed_box_scores() > 0


def _empty_the_stat_list(page: Page) -> None:
    """Remove every stat of the template, one swap at a time."""
    buttons = page.get_by_role("button", name="Remove")
    while left := buttons.count():
        buttons.first.click()
        # The list is swapped in place by htmx, so wait for it to shrink.
        expect(buttons).to_have_count(left - 1)


def _start_game_ranking(page: Page, title: str) -> None:
    """Open the builder with only a game-based stat, and fill title and season."""
    visit(page, "/rankings/new/")
    page.get_by_role("link", name="Balanced efficiency").click()
    page.wait_for_load_state("networkidle")
    # The template's stats are season totals; the options need game box scores.
    _empty_the_stat_list(page)
    page.get_by_text("Add a stat", exact=True).click()
    page.get_by_role("button", name=re.compile("Rushing yards per game")).first.click()
    # The stat list is swapped in place; wait for the new row.
    expect(page.locator("[data-component-row]")).to_have_count(1)
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option(SEASON)
    page.get_by_label("Cohort").select_option(label="FBS and FCS")


def _install_probe(page: Page) -> None:
    """DEBUG (flake probe): log DOM changes that touch the last-N input."""
    page.evaluate(
        """() => {
        window.__probe = [];
        window.__probeStart = performance.now();
        const log = (m) => window.__probe.push(Math.round(performance.now()) + ' ' + m);
        const n = document.getElementById('id_last_n_games');
        n.__orig = true;
        new MutationObserver((records) => {
          for (const r of records) {
            const cur = document.getElementById('id_last_n_games');
            log(r.type + ' target=' + (r.target.id || r.target.nodeName) +
                ' added=' + r.addedNodes.length + ' removed=' + r.removedNodes.length +
                ' sameInput=' + (cur && cur.__orig === true) + ' value=' + (cur && cur.value));
          }
        }).observe(document.body, {childList: true, subtree: true});
        document.addEventListener('change', (e) => log('change ' + (e.target.name || e.target.id)), true);
        document.addEventListener('reset', () => log('form reset'), true);
        document.addEventListener('input', (e) => log('input ' + (e.target.name || e.target.id) + '=' + e.target.value), true);
        document.addEventListener('htmx:before:request', (e) => log('htmx request'), true);
        document.addEventListener('htmx:after:swap', (e) => log('htmx swap'), true);
        window.addEventListener('beforeunload', () => log('unload'));
    }"""
    )


def _saved_slug(page: Page, title: str) -> str:
    """Press Save, wait for the ranking page and return its slug."""
    # DEBUG (flake probe): is the last-N value still in the form just before Save?
    box = page.get_by_label("Each team's last N games")
    forms = page.evaluate("document.querySelectorAll('#builder-form').length")
    print("PROBE before save:", box.input_value(), forms)  # noqa: T201  # temporary probe
    page.get_by_role("button", name="Save ranking").click()
    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
    return page.url.rstrip("/").rsplit("/", 1)[-1]


def test_last_n_and_recency_preview_save_and_reopen(
    member_page: Page, world: World
) -> None:
    """Last N games and recency weighting rank teams, save, and come back as set."""
    page = member_page
    title = f"E2E recent form {world.label}-{secrets.token_hex(2)}"
    _start_game_ranking(page, title)
    _install_probe(page)
    page.get_by_label("Each team's last N games").fill("2")
    page.get_by_label("Recency half-life (weeks)").fill("4")
    page.wait_for_timeout(2000)
    print("PROBE log:", page.evaluate("window.__probe"))  # noqa: T201  # temporary probe
    expect(page.get_by_label("Each team's last N games")).to_have_value("2")
    # The live preview ranks the teams that played.
    expect(page.get_by_text(re.compile(r"[1-9]\d* teams? ranked"))).to_be_visible()
    slug = _saved_slug(page, title)
    world.notes["game_ranking"] = slug
    expect(page.get_by_role("table")).to_be_visible()

    visit(page, f"/rankings/{slug}/edit/")
    expect(page.get_by_label("Each team's last N games")).to_have_value("2")
    expect(page.get_by_label("Recency half-life (weeks)")).to_have_value("4")
    expect(page.get_by_label("Games against FBS opponents only")).not_to_be_checked()


def test_fbs_only_option_is_saved(member_page: Page, world: World) -> None:
    """The FBS-opponents option and the reach-back option are kept on save."""
    page = member_page
    title = f"E2E fbs only {world.label}-{secrets.token_hex(2)}"
    _start_game_ranking(page, title)
    _install_probe(page)
    page.get_by_label("Games against FBS opponents only").check()
    page.get_by_label("Each team's last N games").fill("3")
    page.get_by_label("Reach into last year's games if a team has fewer than N").check()
    page.wait_for_timeout(2000)
    print("PROBE log:", page.evaluate("window.__probe"))  # noqa: T201  # temporary probe
    expect(page.get_by_label("Each team's last N games")).to_have_value("3")
    slug = _saved_slug(page, title)
    visit(page, f"/rankings/{slug}/edit/")
    expect(page.get_by_label("Games against FBS opponents only")).to_be_checked()
    expect(page.get_by_label("Each team's last N games")).to_have_value("3")
    expect(
        page.get_by_label("Reach into last year's games if a team has fewer than N")
    ).to_be_checked()


def test_out_of_range_recency_is_refused(member_page: Page) -> None:
    """A recency half-life outside 1 to 20 is refused on save, with the reason."""
    page = member_page
    _start_game_ranking(page, "E2E bad recency")
    field = page.get_by_label("Recency half-life (weeks)")
    # Drop the browser's own limit so the server's check is what answers.
    field.evaluate("el => el.removeAttribute('max')")
    field.fill("99")
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/rankings/new/"))
    expect(page.get_by_role("alert").first).to_be_visible()


def _open_team_page(page: Page) -> None:
    """Search for Birkdale College and open its team page."""
    visit(page, "/search/")
    page.locator("[data-search-input]:visible").first.fill("Birkdal")
    page.get_by_role("option", name=re.compile("Birkdale")).first.click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/teams/[A-Za-z0-9]+/"))


def test_team_page_shows_medians_next_to_the_bars(member_page: Page) -> None:
    """Each percentile bar names the FBS median (and the conference median)."""
    page = member_page
    _open_team_page(page)
    expect(page.get_by_text(re.compile(r"FBS median \S+")).first).to_be_visible()


def test_team_page_opponent_filter(member_page: Page) -> None:
    """Limiting the team page to conference opponents says what it is showing."""
    page = member_page
    _open_team_page(page)
    team_path = re.sub(r"^https?://[^/]+", "", page.url).split("?")[0]
    page.get_by_label("Games against").select_option(index=1)
    page.get_by_role("button", name="Apply").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"opponents="))
    status = page.get_by_role("status").filter(has_text="Percentile bars and medians")
    expect(status).to_be_visible()
    expect(status).to_contain_text("always use every game")
    # The choice is in the address, so it can be linked; going back clears it.
    visit(page, f"{team_path}?opponents=conference")
    expect(page.get_by_label("Games against")).to_have_value("conference")
    visit(page, team_path)
    expect(page.get_by_label("Games against")).to_have_value("all")


@pytest.mark.usefixtures("ranked")
def test_simulation_as_of_a_past_week(member_page: Page, world: World) -> None:
    """The owner freezes a model at week 3 and reads the simulation's report."""
    if "game_ranking" not in world.notes:
        pytest.skip("needs the game-based ranking made by the first test")
    page = member_page
    slug = str(world.notes["game_ranking"])
    visit(page, f"/rankings/{slug}/make-predictive/")
    page.get_by_label("Name").fill(f"E2E sim model {world.label}")
    page.get_by_role("button", name="Make predictive model").click()
    expect(page).to_have_url(re.compile(r"/models/[\w-]+/$"))

    expect(
        page.get_by_role("heading", name="Simulate as of a past week")
    ).to_be_visible()
    page.get_by_label("Year").fill("2025")
    page.get_by_label("Frozen at week").fill("3")
    page.get_by_role("button", name="Run simulation").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/simulations/"))
    expect(page.get_by_text("Simulation, not a tracked pick").first).to_be_visible()
    # The page refreshes itself while the task runs and ends in a report or a reason.
    expect(page.get_by_text("Running", exact=False)).to_have_count(0, timeout=120_000)
    expect(page.get_by_role("heading", level=1)).to_be_visible()
