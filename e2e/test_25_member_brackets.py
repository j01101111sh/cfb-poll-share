"""Brackets a member makes: the what-if, a hand-made entry, the pool, permissions."""

import re
import secrets
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member, World
from e2e.support.accounts import create_member
from e2e.support.pages import sign_in, visit
from e2e.support.stack import seed_playoff_field

FIELD_PATH = "/brackets/field/2025/cfp-12/"
ENTER_PATH = f"{FIELD_PATH}enter/"
POOL_PATH = f"{FIELD_PATH}pool/"
GAMES = 11  # four first-round games, four quarters, two semis and the final


@pytest.fixture
def field(admin_ready: None) -> None:
    """Enter a 2025 field that stays open (replaces the staff test's field)."""
    assert seed_playoff_field() == 12


def _fill_open_games(page: Page, *, last: bool = False) -> int:
    """Pick a team in every open game that has none; return how many.

    The first listed team by default, the last one with ``last`` (in later rounds
    that is the winner of an earlier game, not a bye).
    """
    picked = 0
    for fieldset in page.locator("fieldset").all():
        radios = fieldset.get_by_role("radio")
        if radios.count() == 0 or fieldset.get_by_role("radio", checked=True).count():
            continue
        (radios.last if last else radios.first).check()
        picked += 1
    return picked


def _enter_whole_bracket(page: Page, *, last: bool = False) -> None:
    """Pick every game, saving after each round so the next round opens."""
    visit(page, ENTER_PATH)
    for _ in range(6):
        if page.get_by_text(f"{GAMES} of {GAMES} games picked.").count():
            return
        if not _fill_open_games(page, last=last):
            break
        page.get_by_role("button", name="Save picks").click()
        page.wait_for_load_state("networkidle")
    expect(page.get_by_text(f"{GAMES} of {GAMES} games picked.")).to_be_visible()


def test_whatif_bracket_from_a_ranking(
    member_page: Page, ranked: None, field: None, world: World
) -> None:
    """The what-if seeds the top twelve of a ranking and sets it beside the field."""
    page = member_page
    visit(page, FIELD_PATH)
    expect(
        page.get_by_role("heading", name="What if you had seeded it?")
    ).to_be_visible()
    page.get_by_label("Ranking").select_option(label=str(world.ranking_title))
    page.get_by_role("button", name="Compare").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"ranking="))
    expect(
        page.get_by_role("heading", name="What if you had seeded it?")
    ).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)


@pytest.mark.usefixtures("modelled", "field")
def test_model_preview_explains_what_it_cannot_score(member_page: Page) -> None:
    """The sample has too few scored teams for a model to pick twelve seeds.

    The page says so plainly (and offers no way to lock), instead of guessing. A
    locked model bracket needs a richer sample season; the picks, lock and
    grading are unit-tested.
    """
    page = member_page
    visit(page, FIELD_PATH)
    page.get_by_role("button", name="Preview bracket").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1)).to_contain_text("bracket for")
    expect(page.get_by_text("a guess is never made")).to_be_visible()
    expect(page.get_by_role("button", name="Lock this bracket")).to_have_count(0)


def test_hand_made_bracket_is_entered_in_the_pool(
    member_page: Page, new_visitor: Callable[..., Page], field: None, friend: Member
) -> None:
    """A member picks every game, shares the entry, and stands in the pool."""
    page = member_page
    _enter_whole_bracket(page)
    name = f"Hand made {friend.username}"
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_label("Who can see it").select_option(label="Everyone on this instance")
    page.get_by_role("button", name="Save picks").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("Saved: 11 of 11 games picked.")).to_be_visible()

    # Reopen: the picks are kept.
    visit(page, ENTER_PATH)
    expect(page.get_by_text(f"{GAMES} of {GAMES} games picked.")).to_be_visible()
    page.get_by_role("link", name="See your bracket").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/brackets/entries/[\w-]+/$"))
    entry_path = re.sub(r"^https?://[^/]+", "", page.url)
    expect(page.get_by_role("heading", name="The picked bracket")).to_be_visible()

    # The pool lists it for another member, who cannot see its picks yet.
    username = f"pooler-{secrets.token_hex(2)}"
    other = new_visitor()
    sign_in(other, username, create_member(username, "Pooler"))
    visit(other, POOL_PATH)
    expect(other.get_by_role("heading", name="Standings")).to_be_visible()
    expect(other.get_by_role("link", name=name)).to_be_visible()
    visit(other, entry_path)
    expect(
        other.get_by_text("Picks are hidden until the first kickoff")
    ).to_be_visible()
    # Their own entry form starts empty: the picks are the owner's alone.
    visit(other, ENTER_PATH)
    expect(other.get_by_text(f"0 of {GAMES} games picked.")).to_be_visible()


def test_changing_an_early_pick_clears_later_ones(
    new_visitor: Callable[..., Page], field: None
) -> None:
    """Before the lock a pick can change, and picks that depended on it are cleared."""
    # A fresh member, so no earlier entry already holds picks.
    username = f"changer-{secrets.token_hex(2)}"
    page = new_visitor()
    sign_in(page, username, create_member(username, "Changer"))
    # Take the later-listed team each time, so the early winners keep advancing.
    _enter_whole_bracket(page, last=True)
    # Flip the first first-round game to its other team and save.
    first_game = page.locator("fieldset").first
    radios = first_game.get_by_role("radio")
    other = radios.nth(1) if radios.nth(0).is_checked() else radios.nth(0)
    other.check()
    page.get_by_role("button", name="Save picks").click()
    page.wait_for_load_state("networkidle")
    expect(
        page.get_by_text("were cleared because the teams that feed them changed.")
    ).to_be_visible()
    expect(page.get_by_text(f"{GAMES} of {GAMES} games picked.")).to_have_count(0)


@pytest.mark.one_viewport
def test_signed_out_visitors_cannot_open_brackets(
    new_visitor: Callable[..., Page],
) -> None:
    """The entry page, the pool and the field all send a stranger to sign in."""
    page = new_visitor()
    for path in (ENTER_PATH, POOL_PATH, FIELD_PATH):
        page.goto(path)
        page.wait_for_load_state("networkidle")
        expect(page).to_have_url(re.compile(r"/accounts/login/"))


@pytest.mark.one_viewport
def test_only_staff_edit_the_field(member_page: Page, field: None) -> None:
    """A member is refused the page that edits the field, and the link is not shown."""
    page = member_page
    visit(page, FIELD_PATH)
    expect(page.get_by_role("link", name="Edit the field")).to_have_count(0)
    assert (
        page.request.get("/brackets/field/edit/?season=2025&format=cfp-12").status
        == 403
    )
