"""Staff enter a playoff field, and a member opens it and previews a bracket."""

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import World
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

# Far enough ahead that the field is never frozen while the suite runs.
FIRST_KICKOFF = "2099-12-20T20:00"
FIELD_PATH = "/brackets/field/2025/cfp-12/"


@pytest.mark.usefixtures("admin_ready")
def test_staff_enter_the_playoff_field(page: Page) -> None:
    """The admin picks twelve seeds and a first kickoff, and the field page opens."""
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, "/brackets/")
    page.get_by_label("Season", exact=True).fill("2025")
    page.get_by_role("button", name="Enter or edit a field").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/brackets/field/edit/"))
    for seed in range(1, 13):
        # Option 0 is the "Choose a team" placeholder; the sample has 23 teams.
        page.locator(f"#id_seed_{seed}").select_option(index=seed)
    page.get_by_label("First playoff kickoff (UTC)").fill(FIRST_KICKOFF)
    page.get_by_role("button", name="Save field").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(FIELD_PATH))
    expect(
        page.get_by_role("heading", level=1, name="2025 12-team playoff")
    ).to_be_visible()


@pytest.mark.usefixtures("admin_ready")
def test_field_edit_is_for_staff_only(member_page: Page) -> None:
    """A member sees the field but is refused the page that edits it."""
    page = member_page
    visit(page, "/brackets/")
    expect(page.get_by_role("link", name=re.compile("2025 · 12-team"))).to_be_visible()
    expect(page.get_by_role("button", name="Enter or edit a field")).to_have_count(0)
    response = page.request.get("/brackets/field/edit/?season=2025&format=cfp-12")
    assert response.status == 403


@pytest.mark.usefixtures("admin_ready")
def test_member_opens_the_field(member_page: Page) -> None:
    """The field page lists the seeds and offers the member their models."""
    page = member_page
    visit(page, FIELD_PATH)
    expect(page.get_by_role("heading", name="The field")).to_be_visible()
    expect(page.get_by_role("heading", name="Make a bracket")).to_be_visible()
    expect(page.get_by_role("link", name="Edit the field")).to_have_count(0)


@pytest.mark.usefixtures("admin_ready", "modelled")
def test_preview_a_bracket(member_page: Page, world: World) -> None:
    """Previewing makes a plan, or says plainly why the sample cannot.

    The sample season has too few ranked teams for the model to score all twelve
    seeds, so the page explains that. Either way it must pass the page checks.
    """
    page = member_page
    visit(page, FIELD_PATH)
    page.get_by_label("Model").select_option(index=0)
    page.get_by_role("button", name="Preview bracket").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/brackets/field/2025/cfp-12/new/"))
    expect(page.get_by_role("heading", level=1)).to_contain_text("bracket for")
    world.notes["bracket_preview"] = page.url


@pytest.mark.one_viewport
def test_signed_out_visitors_cannot_see_brackets(
    new_visitor: Callable[..., Page],
) -> None:
    """Brackets are for members: a stranger is sent to sign in."""
    page = new_visitor()
    page.goto("/brackets/")
    expect(page).to_have_url(re.compile(r"/accounts/login/"))
