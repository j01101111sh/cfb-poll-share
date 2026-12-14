"""Efficiency stats under a game filter: refused before the counts exist, ranked after."""

import re

import pytest
from playwright.sync_api import Page, expect

from e2e.support.pages import visit
from e2e.support.stack import seed_efficiency_counts

FORMULA = "off_success_rate"
RANKED = re.compile(r"\d+ teams? ranked")


def _open_formula_builder(page: Page) -> None:
    """Open the formula builder with an efficiency stat, as a season-stat ranking.

    Season stats rank teams with no game filter, which also shows the live
    preview is working before the filter is switched on.
    """
    visit(page, "/rankings/new/formula/")
    page.get_by_label("Title").fill("E2E efficiency filter")
    page.get_by_label("Season", exact=True).select_option("2025")
    page.locator("#id_formula").fill(FORMULA)
    expect(page.get_by_text(RANKED)).to_be_visible()


# It writes to the stack, so it runs once, on the first viewport pass.
@pytest.mark.one_viewport
def test_efficiency_stat_with_a_filter_before_and_after_the_counts(
    member_page: Page,
) -> None:
    """A last-N filter refuses the stat until per-game counts exist, then ranks.

    Without per-game counts a filtered formula cannot read ``off_success_rate``
    and says so. After the counts are written (what the ``game_advanced`` sync
    does) the same form previews the sample teams.
    """
    page = member_page
    _open_formula_builder(page)
    page.get_by_label("Each team's last N games").fill("3")
    expect(page.get_by_text("A formula needs every stat it reads")).to_be_visible()
    expect(page.get_by_text(RANKED)).to_have_count(0)

    assert seed_efficiency_counts() > 0

    # A fresh page: the preview is rebuilt from the stored counts.
    _open_formula_builder(page)
    page.get_by_label("Each team's last N games").fill("3")
    expect(page.get_by_text(RANKED)).to_be_visible()
    expect(page.get_by_text("A formula needs every stat it reads")).to_have_count(0)
