"""Tests for the ``frontend`` template tags."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.template import Context, Template
from django.test import override_settings

from core.services.frontend_manifest import FrontendManifestError

FIXTURE = Path(__file__).parent / "fixtures" / "frontend_manifest.json"


@pytest.fixture(autouse=True)
def recorded_manifest() -> Iterator[None]:
    """Point the tags at the recorded manifest for every test in this module."""
    with override_settings(FRONTEND_MANIFEST_PATH=FIXTURE):
        yield


def render(source: str) -> str:
    """Render ``source`` with the ``frontend`` library loaded."""
    return Template("{% load frontend %}" + source).render(Context())


def test_frontend_entry_renders_script_entry() -> None:
    """A script entry renders stylesheets, then preloads, then the module."""
    assert render('{% frontend_entry "frontend/src/main.ts" %}').splitlines() == [
        '<link rel="stylesheet" href="/static/dist/assets/main-Cq9aA1bB.css">',
        '<link rel="stylesheet" href="/static/dist/assets/shared-Kk2LmN3o.css">',
        '<link rel="modulepreload" href="/static/dist/assets/shared-Bx1yQ2aZ.js">',
        '<link rel="modulepreload" href="/static/dist/assets/util-Q7r8S9tU.js">',
        '<script type="module" src="/static/dist/assets/main-D26Jiqou.js"></script>',
    ]


def test_frontend_entry_renders_stylesheet_entry() -> None:
    """A CSS entry renders a single stylesheet link."""
    assert (
        render('{% frontend_entry "frontend/src/styles/main.css" %}')
        == '<link rel="stylesheet" href="/static/dist/assets/main-BoNrWLly.css">'
    )


def test_frontend_entry_output_has_no_inline_code() -> None:
    """Every script has a ``src`` and an empty body, and nothing sets ``style``.

    This keeps pages working under the strict CSP planned in E3-03.
    """
    html = render(
        '{% frontend_entry "frontend/src/styles/main.css" %}'
        '{% frontend_entry "frontend/src/main.ts" %}'
    )
    scripts = re.findall(
        r"<script\b([^>]*)>(.*?)</script[^>]*>", html, flags=re.S | re.I
    )
    assert scripts
    assert all('src="' in attrs and body == "" for attrs, body in scripts)
    assert "<style" not in html
    assert "style=" not in html


def test_frontend_asset_renders_url() -> None:
    """``frontend_asset`` renders the hashed static URL of one file."""
    assert (
        render("{% frontend_asset 'frontend/src/img/logo.svg' %}")
        == "/static/dist/assets/logo-H1i2J3k4.svg"
    )


@override_settings(STATIC_URL="https://cdn.example.test/s/")
def test_frontend_entry_follows_static_url() -> None:
    """URLs come from the staticfiles storage, so ``STATIC_URL`` is honoured."""
    assert 'href="https://cdn.example.test/s/dist/assets/main-BoNrWLly.css"' in render(
        '{% frontend_entry "frontend/src/styles/main.css" %}'
    )


def test_frontend_entry_unknown_entry_raises() -> None:
    """An entry missing from the manifest fails loudly instead of rendering nothing."""
    with pytest.raises(FrontendManifestError):
        render('{% frontend_entry "frontend/src/missing.ts" %}')
