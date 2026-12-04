"""Guards that keep string-evaluating htmx features out of templates (ADR 0004)."""

import re
from pathlib import Path

from django.conf import settings

# hx-on:*, js:/javascript: values, and [..] trigger filters all evaluate strings.
FORBIDDEN = (
    (re.compile(r"\bhx-on[:\-]"), "hx-on attributes"),
    (re.compile(r"""=\s*["']\s*(?:js|javascript):""", re.IGNORECASE), "js: values"),
    (
        re.compile(r"""hx-trigger\s*=\s*["'][^"']*\["""),
        "trigger filters",
    ),
)


def test_no_template_uses_string_evaluating_htmx_features() -> None:
    """Scan every template; the CSP would block these, so they must not ship."""
    root = Path(settings.BASE_DIR)
    offenders: list[str] = []
    for path in root.rglob("templates/**/*.html"):
        relative = path.relative_to(root)
        # Skip the virtualenv, dependencies and other hidden folders.
        if "node_modules" in relative.parts or relative.parts[0].startswith("."):
            continue
        text = path.read_text()
        offenders.extend(
            f"{relative}: {reason}"
            for pattern, reason in FORBIDDEN
            if pattern.search(text)
        )
    assert offenders == []


def test_guard_patterns_catch_the_banned_features() -> None:
    """Each pattern matches an example, so the scan cannot pass by being blind."""
    samples = (
        '<div hx-on:click="x()">',
        '<div hx-vals="js:{a: 1}">',
        '<div hx-trigger="click[ready]">',
    )
    for sample in samples:
        assert any(pattern.search(sample) for pattern, _ in FORBIDDEN), sample
