"""Staff-only features: webhooks, the sync pages, the lock panel and feature toggles."""

import re
import secrets
from collections.abc import Callable, Generator

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import Member
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

# Loopback and port 9 (discard): no DNS, and nothing answers, so a test
# delivery fails fast the same way in every environment.
HOOK_URL = "http://127.0.0.1:9/e2e-hook"


@pytest.fixture
def staff_page(page: Page, admin_ready: None) -> Page:
    """The default page, signed in as the admin."""
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    return page


def test_webhook_create_edit_test_and_delete(staff_page: Page) -> None:
    """Staff add a generic endpoint, rename it, send a test and delete it."""
    page = staff_page
    name = f"E2E hook {secrets.token_hex(2)}"
    visit(page, "/ops/webhooks/")
    page.get_by_role("link", name="Add an endpoint").click()
    page.wait_for_load_state("networkidle")
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_label("Service", exact=True).select_option(label="Generic JSON")
    page.get_by_label("URL", exact=True).fill(HOOK_URL)
    page.get_by_label("Secret (optional)").fill("e2e-signing-secret")
    page.get_by_label("Allow a private or loopback address", exact=False).check()
    page.get_by_role("button", name="Save").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("The endpoint was saved.")).to_be_visible()
    # The list shows the host and that a secret is saved, never the URL or secret.
    card = page.locator("section", has=page.get_by_role("heading", name=name))
    expect(card.get_by_text("127.0.0.1")).to_be_visible()
    expect(card.get_by_text("secret saved")).to_be_visible()
    expect(card.get_by_text("Nothing sent yet.")).to_be_visible()
    expect(page.get_by_text("e2e-signing-secret")).to_have_count(0)
    expect(page.get_by_text("e2e-hook")).to_have_count(0)

    # Edit: rename. A blank URL and secret keep the saved ones. The edit form
    # does not show the saved name, service or private-address box (#628), so
    # they are filled in again here.
    card.get_by_role("link", name="Edit").click()
    page.wait_for_load_state("networkidle")
    renamed = f"{name} renamed"
    page.get_by_label("Name", exact=True).fill(renamed)
    page.get_by_label("Service", exact=True).select_option(label="Generic JSON")
    page.get_by_label("Allow a private or loopback address", exact=False).check()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("The endpoint was saved.")).to_be_visible()
    card = page.locator("section", has=page.get_by_role("heading", name=renamed))
    expect(card.get_by_text("secret saved")).to_be_visible()

    # A test message goes out now; nothing listens on port 9, so it fails, and
    # the page says so without showing the URL.
    card.get_by_role("button", name="Send test").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text(f"Test to {renamed} failed:")).to_be_visible()

    card = page.locator("section", has=page.get_by_role("heading", name=renamed))
    card.get_by_role("button", name="Delete").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("The endpoint was deleted.")).to_be_visible()
    expect(page.get_by_role("heading", name=renamed)).to_have_count(0)


def test_webhook_refuses_a_private_address_by_default(staff_page: Page) -> None:
    """Without the private-address box, a loopback URL is refused with a reason."""
    page = staff_page
    visit(page, "/ops/webhooks/new/")
    page.get_by_label("Name", exact=True).fill("E2E refused hook")
    page.get_by_label("Service", exact=True).select_option(label="Generic JSON")
    page.get_by_label("URL", exact=True).fill(HOOK_URL)
    page.get_by_role("button", name="Save").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/ops/webhooks/new/"))
    expect(page.locator(".text-danger, [role=alert]").first).to_be_visible()


@pytest.mark.one_viewport
def test_webhook_pages_are_staff_only(
    member_page: Page, new_visitor: Callable[..., Page]
) -> None:
    """A member and a stranger get 404 on the webhook pages."""
    for path in ("/ops/webhooks/", "/ops/webhooks/new/"):
        assert member_page.request.get(path).status == 404, path
        assert new_visitor().request.get(path).status == 404, path


def test_manual_sync_and_backfill_show_their_estimates(staff_page: Page) -> None:
    """Both forms show the CFBD call estimate and the quota reserve before running."""
    page = staff_page
    visit(page, "/ops/sync/")
    page.get_by_label("Season:", exact=False).first.fill("2025")
    page.get_by_role("button", name="Review estimate").click()
    page.wait_for_load_state("networkidle")
    expect(
        page.get_by_role("heading", level=1, name="Sync season 2025")
    ).to_be_visible()
    expect(page.get_by_text("CFBD calls this will make")).to_be_visible()
    expect(
        page.get_by_text(re.compile(r"Quota: \d+ of \d+ used this month"))
    ).to_be_visible()
    # Back leaves without starting anything.
    page.get_by_role("link", name="Back").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/ops/sync/$"))
    expect(page.get_by_text("No sync is running.")).to_be_visible()

    page.get_by_label("Seasons:", exact=False).fill("2024")
    # Nothing is ticked by default; "Check all" ticks every resource.
    expect(page.get_by_role("checkbox", checked=True)).to_have_count(0)
    page.get_by_role("button", name="Check all").click()
    expect(page.get_by_role("checkbox", checked=False)).to_have_count(0)
    page.get_by_role("button", name="Check none").click()
    expect(page.get_by_role("checkbox", checked=True)).to_have_count(0)
    page.get_by_role("button", name="Check all").click()
    page.get_by_role("button", name="Review plan").click()
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", level=1, name="Backfill 2024")).to_be_visible()
    expect(
        page.get_by_text("The 50-call reserve for locking and grading stays untouched.")
    ).to_be_visible()


def test_confirming_a_sync_starts_it(staff_page: Page) -> None:
    """Confirming starts the run and the sync page says so.

    The stack has no CFBD key, so the run ends at once without making a call; the
    quota ledger stays at zero.
    """
    page = staff_page
    visit(page, "/ops/sync/")
    page.get_by_label("Season:", exact=False).first.fill("2025")
    page.get_by_role("button", name="Review estimate").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Confirm and start").click()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(r"/ops/sync/\?notice=manual"))
    expect(page.get_by_text("Sync started. Progress shows below.")).to_be_visible()


def test_ops_dashboard_panels_load(staff_page: Page) -> None:
    """The dashboard's panels refresh by htmx; the lock-sweep panel reports a sweep."""
    page = staff_page
    visit(page, "/ops/")
    for heading in ("CFBD quota", "Worker and schedule", "Sync runs", "Pick locking"):
        expect(page.get_by_role("heading", name=heading)).to_be_visible()
    # The scheduler sweeps every few minutes; a freshly started shard stack may not
    # have finished one yet, so the empty state is accepted too.
    expect(
        page.get_by_text(
            re.compile(
                r"Last sweep finished|No lock sweep has finished yet"
                r"|No sweep has finished"
            )
        )
    ).to_be_visible()
    for panel in ("quota", "worker", "runs", "quality", "locks"):
        response = page.request.get(f"/ops/panels/{panel}/")
        assert response.status == 200, panel


@pytest.fixture
def group_poll_switch(staff_page: Page) -> Generator[Page]:
    """Turn the Group Poll off in the admin for a test, and always turn it back on."""
    page = staff_page
    page.goto("/admin/core/sitesetting/add/")
    page.get_by_label("Key").select_option("FEATURE_GROUP_POLL")
    page.get_by_label("Value").fill("false")
    page.get_by_role("button", name="Save", exact=True).click()
    page.wait_for_load_state("networkidle")
    yield page
    page.goto("/admin/core/sitesetting/")
    row = page.locator("tr", has_text="FEATURE_GROUP_POLL")
    row.get_by_role("checkbox").check()
    page.locator("select[name=action]").select_option(
        label="Delete selected site settings"
    )
    page.get_by_role("button", name="Run").click()
    page.get_by_role("button", name=re.compile("Yes, I.m sure")).click()
    page.wait_for_load_state("networkidle")


@pytest.mark.one_viewport
def test_turning_a_feature_off_hides_it(
    group_poll_switch: Page,
    new_visitor: Callable[..., Page],
    friend: Member,
) -> None:
    """With the Group Poll off in Site settings its pages are 404 and its link is gone."""
    member = new_visitor()
    sign_in(member, friend.username, friend.password)
    assert member.request.get("/group-poll/").status == 404
    visit(member, "/rankings/")
    expect(member.get_by_role("link", name="Group Poll")).to_have_count(0)


@pytest.mark.xfail(
    strict=True,
    reason="#628: the edit form does not show the saved values. Remove this "
    "marker (and the re-entry in the test above) when it is fixed.",
)
def test_webhook_edit_form_shows_the_saved_values(staff_page: Page) -> None:
    """Opening an endpoint to edit starts from what was saved."""
    page = staff_page
    name = f"E2E prefill {secrets.token_hex(2)}"
    visit(page, "/ops/webhooks/new/")
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_label("Service", exact=True).select_option(label="Generic JSON")
    page.get_by_label("URL", exact=True).fill(HOOK_URL)
    page.get_by_label("Allow a private or loopback address", exact=False).check()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("The endpoint was saved.")).to_be_visible()
    card = page.locator("section", has=page.get_by_role("heading", name=name))
    try:
        card.get_by_role("link", name="Edit").click()
        page.wait_for_load_state("networkidle")
        expect(page.get_by_label("Name", exact=True)).to_have_value(name)
        expect(page.get_by_label("Service", exact=True)).to_have_value("generic")
        expect(
            page.get_by_label("Allow a private or loopback address", exact=False)
        ).to_be_checked()
    finally:
        # Delete the endpoint whether or not the checks above held.
        visit(page, "/ops/webhooks/")
        page.locator("section", has=page.get_by_role("heading", name=name)).get_by_role(
            "button", name="Delete"
        ).click()
        page.wait_for_load_state("networkidle")
