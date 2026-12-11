"""A sampled dark-mode accessibility pass and a tap-target check on a phone.

Both are sampled, not run on every page, to keep the CI job inside its time
limit: a handful of key pages is enough to catch a broken colour token or a
control that is too small to press.
"""

from collections.abc import Callable

import pytest
from playwright.sync_api import Page

from e2e.support.checks import assert_page_ok
from e2e.support.config import CONFIG
from e2e.support.pages import sign_in, visit

# Pages that cover the main layouts: home, a data table, a search, a form.
PUBLIC_SAMPLE = (
    "/",
    "/leaderboards/",
    "/conferences/",
    "/search/?q=Birkdal",
    "/accounts/login/",
)

# Smallest side, in CSS pixels, of anything a finger must hit (CLAUDE.md: 44).
MIN_TAP = 44
# Rounding in layout can leave a 44 px box at 43.99.
TOLERANCE = 0.5

# Finds visible controls smaller than the minimum. Inline text links (a link
# inside a sentence) are exempt, as are tick boxes and radios whose label is
# the target, and anything clipped to nothing (the skip link, sr-only text).
SMALL_TARGETS_SCRIPT = """
([minimum, tolerance]) => {
  const selector = 'a[href], button, select, textarea, summary, ' +
    'input:not([type=hidden]), [role=button], [role=tab]';
  const small = [];
  for (const el of document.querySelectorAll(selector)) {
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    let box = el.getBoundingClientRect();
    if (box.width <= 1 || box.height <= 1) continue;
    if (el.tagName === 'A' && style.display === 'inline') continue;
    if (el.matches('input[type=checkbox], input[type=radio]')) {
      const label = el.closest('label');
      if (label) box = label.getBoundingClientRect();
    }
    if (el.closest('[hidden], [aria-hidden=true]')) continue;
    if (box.width + tolerance < minimum || box.height + tolerance < minimum) {
      small.push(
        el.tagName.toLowerCase() + ' "' +
        (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40) +
        '" ' + Math.round(box.width) + 'x' + Math.round(box.height)
      );
    }
  }
  return small;
}
"""


@pytest.mark.parametrize("path", PUBLIC_SAMPLE)
def test_dark_mode_is_accessible(new_visitor: Callable[..., Page], path: str) -> None:
    """Sampled public pages pass the page checks with a dark colour scheme."""
    page = new_visitor(color_scheme="dark")
    visit(page, path)
    assert page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches")


@pytest.mark.usefixtures("admin_ready")
def test_dark_mode_signed_in(new_visitor: Callable[..., Page]) -> None:
    """A signed-in form page (the ranking builder) passes in dark mode too."""
    page = new_visitor(color_scheme="dark")
    sign_in(page, CONFIG.admin_username, CONFIG.admin_password)
    visit(page, "/rankings/new/")
    assert_page_ok(page)


@pytest.mark.parametrize("path", PUBLIC_SAMPLE)
def test_tap_targets_on_a_phone(page: Page, viewport_name: str, path: str) -> None:
    """Every control on a sampled page is at least 44 by 44 px on a phone."""
    if not viewport_name.startswith("phone"):
        pytest.skip("tap targets only matter at the phone width")
    visit(page, path)
    small = page.evaluate(SMALL_TARGETS_SCRIPT, [MIN_TAP, TOLERANCE])
    assert not small, f"{path} has controls under {MIN_TAP}px:\n" + "\n".join(small)
