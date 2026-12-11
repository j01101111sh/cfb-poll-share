"""The E14 pages at phone width: no sideways scroll, and big enough controls.

E13-12 (#454). Every page here is opened with `visit()`, which already runs
the console, CSP, axe and sideways-scroll checks. The phone pass then checks
that every control is at least 44 by 44 px.
"""

import pytest
from playwright.sync_api import Page

from e2e.support.checks import MIN_TAP, SMALL_TARGETS_SCRIPT, TOLERANCE
from e2e.support.pages import visit

# Builders and views added after the first E2E suite: conferences, the BCS
# comparison, the stage, game-points, formula and consensus builders, the
# hand-ordered builder, and the bracket pages.
E14_PAGES = (
    "/conferences/",
    "/rankings/bcs/",
    "/rankings/new/stages/",
    "/rankings/new/points/",
    "/rankings/new/formula/",
    "/rankings/new/consensus/",
    "/rankings/new/manual/",
    "/brackets/",
)

# Every page needs only a signed-in member, so the module can run alone. The
# bracket tree itself needs an entered field and a model; it is checked by hand.
pytestmark = pytest.mark.usefixtures("admin_ready")


@pytest.mark.parametrize("path", E14_PAGES)
def test_e14_pages_fit_a_phone(
    member_page: Page, viewport_name: str, path: str
) -> None:
    """Each page opens cleanly and its controls are tap-sized on a phone."""
    visit(member_page, path)
    if not viewport_name.startswith("phone"):
        return
    small = member_page.evaluate(SMALL_TARGETS_SCRIPT, [MIN_TAP, TOLERANCE])
    assert not small, f"{path} has controls under {MIN_TAP}px:\n" + "\n".join(small)
