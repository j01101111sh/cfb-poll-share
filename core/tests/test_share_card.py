"""Tests for the SVG share card renderer (#496)."""

from dataclasses import replace
from typing import Any
from xml.etree import ElementTree

import pytest

from core.services.share_card import CardRow, ShareCard, clip, render_svg, svg_response

pytestmark = pytest.mark.usefixtures("recorded_manifest")

SVG_NS = "{http://www.w3.org/2000/svg}"


def _card(**changes: Any) -> ShareCard:  # noqa: ANN401  # forwarded to dataclasses.replace for any field
    """Return a small card, with ``changes`` applied."""
    base = ShareCard(
        title="Top teams",
        subtitle="2031, Week 3",
        rows=(
            CardRow("#1", "Alpha", "1.20"),
            CardRow("#2", "Bravo", "0.40", tone="bad"),
        ),
        footer="Site",
        name="ranking-abc-top10",
    )
    return replace(base, **changes)


def test_the_svg_is_well_formed_and_has_one_line_per_row() -> None:
    """The output parses as XML, is labelled, and draws every row's text."""
    root = ElementTree.fromstring(render_svg(_card()))
    texts = [t.text for t in root.iter(f"{SVG_NS}text")]
    assert root.get("role") == "img"
    assert "Alpha" in texts
    assert "#2" in texts
    assert root.find(f"{SVG_NS}title") is not None
    assert root.find(f"{SVG_NS}desc") is not None


def test_text_from_people_is_escaped() -> None:
    """A title or team name cannot add markup, a script or a link to the picture."""
    evil = '</text><script>alert(1)</script><a href="x">&'
    svg = render_svg(_card(title=evil, rows=(CardRow("#1", evil, evil),)))
    assert "<script" not in svg
    assert "<a " not in svg
    ElementTree.fromstring(svg)  # still well formed


def test_the_card_has_no_style_script_or_external_reference() -> None:
    """The picture is self-contained so the strict CSP and any chat app accept it."""
    svg = render_svg(_card())
    for banned in ("<script", "<style", "href=", "xlink", "<image", "url("):
        assert banned not in svg


def test_long_text_is_clipped_with_an_ellipsis() -> None:
    """Text over the limit is cut and marked so it never overflows the card."""
    assert clip("x" * 100, 10) == "x" * 9 + "…"
    assert clip("  two   words ", 20) == "two words"


def test_alt_text_reads_the_whole_card() -> None:
    """The description lists the title and every row for a screen reader."""
    alt = _card().alt_text
    assert alt.startswith("Top teams. 2031, Week 3.")
    assert "#1 Alpha, 1.20" in alt
    assert "#2 Bravo, 0.40" in alt


def test_height_grows_with_the_rows() -> None:
    """More rows make a taller card on the same width."""
    short = ElementTree.fromstring(render_svg(_card()))
    tall = ElementTree.fromstring(
        render_svg(_card(rows=tuple(CardRow("#1", "A") for _ in range(10))))
    )
    assert short.get("width") == tall.get("width")
    assert int(tall.get("height", "0")) > int(short.get("height", "0"))


def test_the_response_is_locked_down_and_can_be_a_download() -> None:
    """It is an SVG, never cached or sniffed, and a file when asked."""
    response = svg_response(_card())
    assert response["Content-Type"] == "image/svg+xml"
    assert "default-src 'none'" in response["Content-Security-Policy"]
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in response["Cache-Control"]
    assert "Content-Disposition" not in response
    saved = svg_response(_card(), download=True)
    assert 'attachment; filename="ranking-abc-top10-' in saved["Content-Disposition"]
    assert saved["Content-Disposition"].endswith('.svg"')
