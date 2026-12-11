"""Checks run on every page the journey opens: console, CSP, axe and layout."""

import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import BrowserContext, ConsoleMessage, Page, Request, Response

logger = logging.getLogger(__name__)

# Reports a Content-Security-Policy violation as a console error, so one
# listener catches both a blocked resource and a script that threw. Browsers
# already log the violation, but this keeps the failure self-explaining.
CSP_LISTENER_SCRIPT = """
document.addEventListener('securitypolicyviolation', (event) => {
  console.error(
    'CSP violation: ' + event.violatedDirective + ' blocked ' +
    (event.blockedURI || 'inline') + ' on ' + event.documentURI
  );
});
"""

# A request the browser cancelled itself (a navigation that replaced another, a
# download starting) is not a failure.
ABORTED_FAILURE = "net::ERR_ABORTED"

BLOCKING_IMPACTS = ("serious", "critical")

# Findings that are real, filed and not fixed yet: axe rule id -> where it is
# allowed and the issue that removes the entry. Keep this empty when you can.
# A rule not listed here, or on another path, still fails the test.
KNOWN_VIOLATIONS: dict[str, tuple[str, str]] = {}


@dataclass
class ConsoleGuard:
    """Collects console errors, uncaught page errors and failed requests."""

    problems: list[str] = field(default_factory=list)
    allowed: list[str] = field(default_factory=list)

    def attach(self, context: BrowserContext) -> None:
        """Start listening on every page opened in ``context``."""
        context.add_init_script(CSP_LISTENER_SCRIPT)
        context.on("console", self._on_console)
        context.on("weberror", lambda error: self._record(f"page error: {error.error}"))
        context.on("requestfailed", self._on_request_failed)
        context.on("response", self._on_response)

    def _on_request_failed(self, request: Request) -> None:
        """Record a request that never got a response, except browser aborts."""
        failure = request.failure or "unknown failure"
        if ABORTED_FAILURE in failure:
            return
        self._record(f"request failed: {request.method} {request.url}: {failure}")

    def _on_response(self, response: Response) -> None:
        """Record a server error, including a failed htmx swap or broken asset."""
        if response.status >= 500:
            self._record(
                f"server error: {response.status} {response.request.method} "
                f"{response.url}"
            )

    def _on_console(self, message: ConsoleMessage) -> None:
        """Record error-level console output."""
        if message.type == "error":
            self._record(f"console error: {message.text}")

    def _record(self, text: str) -> None:
        """Keep ``text`` unless the test said it expects it."""
        if any(fragment in text for fragment in self.allowed):
            return
        logger.error("Browser problem: %s", text)
        self.problems.append(text)


def serious_violations(page: Page) -> list[dict[str, Any]]:
    """Return axe violations with serious or critical impact on ``page``."""
    results = Axe().run(page)
    violations: list[dict[str, Any]] = results.response["violations"]
    path = urlsplit(page.url).path
    return [
        v
        for v in violations
        if v.get("impact") in BLOCKING_IMPACTS and not _is_known(v["id"], path)
    ]


def _is_known(rule: str, path: str) -> bool:
    """Return True when ``rule`` on ``path`` is a filed finding in KNOWN_VIOLATIONS."""
    known = KNOWN_VIOLATIONS.get(rule)
    return known is not None and path.startswith(known[0])


def describe_violations(violations: list[dict[str, Any]]) -> str:
    """Format axe violations as one readable line each, with a few targets."""
    lines = []
    for violation in violations:
        targets = [
            ", ".join(str(t) for t in node["target"]) for node in violation["nodes"][:3]
        ]
        lines.append(
            f"{violation['impact']} {violation['id']}: {violation['help']} "
            f"({len(violation['nodes'])} nodes, e.g. {'; '.join(targets)})"
        )
    return "\n".join(lines)


def assert_accessible(page: Page) -> None:
    """Fail when axe finds a serious or critical violation on the current page."""
    violations = serious_violations(page)
    assert not violations, (
        f"axe violations on {page.url}:\n{describe_violations(violations)}"
    )


def assert_no_sideways_scroll(page: Page) -> None:
    """Fail when the page is wider than the window (a layout break on phones)."""
    overflow = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 0, f"{page.url} scrolls sideways by {overflow}px"


def assert_page_ok(page: Page) -> None:
    """Run the checks every page must pass: heading, layout and accessibility."""
    page.wait_for_load_state("networkidle")
    assert page.locator("h1").count() >= 1, f"{page.url} has no h1"
    assert_no_sideways_scroll(page)
    assert_accessible(page)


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
