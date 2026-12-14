"""Efficiency stats under a game filter: refused before the counts exist, ranked after."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.support.pages import visit
from e2e.support.stack import seed_efficiency_counts

FORMULA = "off_success_rate"


def _fill_formula_with_last_n(page: Page) -> None:
    """Open the formula builder with an efficiency stat and a last-N window."""
    visit(page, "/rankings/new/formula/")
    page.get_by_label("Season", exact=True).select_option("2025")
    last_n = page.get_by_label("Each team's last N games")
    last_n.fill("3")
    # Leaving the field fires ``change``, which refreshes the preview at once.
    last_n.press("Tab")
    page.wait_for_load_state("networkidle")
    # Typing the formula last leaves one preview request with every field set;
    # earlier ones could otherwise be dropped while another is in flight.
    page.locator("#id_formula").fill(FORMULA)


# It writes to the stack, so it runs once, on the first viewport pass.
@pytest.mark.one_viewport
def test_efficiency_stat_with_a_filter_before_and_after_the_counts(
    member_page: Page,
) -> None:
    """The preview explains the missing source, then ranks once counts are stored.

    Without per-game counts a filtered formula cannot read ``off_success_rate``
    and says so. After the counts are written (what the ``game_advanced`` sync
    does) the same form previews the three sample teams.
    """
    page = member_page
    seen: list[str] = []
    page.on(
        "response",
        lambda r: (
            seen.append(f"{r.status} {r.url} {r.request.post_data}")
            if "preview" in r.url
            else None
        ),
    )
    _fill_formula_with_last_n(page)
    try:
        expect(page.locator("#builder-preview")).to_contain_text(
            re.compile("needs every stat it reads"), timeout=8000
        )
    except AssertionError as error:
        raise AssertionError(f"{error}\nPREVIEW REQUESTS: {seen}") from error
    # Checking the whole panel keeps the actual text in a failure message.
    expect(page.locator("#builder-preview")).to_contain_text(
        re.compile("needs every stat it reads")
    )
    expect(page.get_by_text("3 teams ranked")).to_have_count(0)

    assert seed_efficiency_counts() > 0

    # A fresh page: the preview is rebuilt from the stored counts.
    _fill_formula_with_last_n(page)
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    expect(page.get_by_text("no game-by-game source")).to_have_count(0)
