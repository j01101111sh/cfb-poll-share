"""Shareable image cards, drawn as SVG from a template (#496).

A card is a title, a short list of rows and a footer on a fixed-width canvas
that stays readable when a phone shrinks it. The SVG is rendered by a Django
template, so every string a person typed (a ranking title, a team name) is
escaped for XML. The picture has no script, style element or external
reference, so it is safe to serve from the app's own origin under the strict
CSP. No PNG is made on the server: the page turns the SVG into a PNG in the
browser (``frontend/src/share-image.ts``), which needs no new dependency.
"""

import logging
from dataclasses import dataclass

from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils.cache import add_never_cache_headers

from core.services.export_stream import as_download, export_filename

logger = logging.getLogger(__name__)

# Canvas geometry in SVG user units. The width is fixed so a card always has
# the same shape in a chat; the height grows with the rows.
CARD_WIDTH = 720
HEADER_HEIGHT = 120
ROW_HEIGHT = 44
FOOTER_HEIGHT = 64
# Longest text, in characters, before it is cut with an ellipsis.
MAX_LABEL = 34
MAX_VALUE = 22
MAX_TITLE = 48
MAX_SUBTITLE = 64

# What the response may do: draw itself and nothing else, even if opened directly.
SVG_CSP = "default-src 'none'; style-src 'none'; sandbox"


@dataclass(frozen=True, slots=True)
class CardRow:
    """One line of a card: a marker on the left, a label, and a value on the right."""

    marker: str
    label: str
    value: str = ""
    # "good", "bad" or "" colours the value; the words always say the same thing.
    tone: str = ""


@dataclass(frozen=True, slots=True)
class ShareCard:
    """The content of one card and the text that describes it to a screen reader."""

    title: str
    subtitle: str
    rows: tuple[CardRow, ...]
    footer: str
    # Used as the file name stem, so it is slugified on the way out.
    name: str

    @property
    def alt_text(self) -> str:
        """Return a plain-text description of the whole card for ``alt``."""
        lines = [f"{self.title}. {self.subtitle}." if self.subtitle else self.title]
        lines.extend(
            f"{row.marker} {row.label}" + (f", {row.value}" if row.value else "")
            for row in self.rows
        )
        return " ".join(lines)


def clip(text: str, limit: int) -> str:
    """Return ``text`` on one line, cut to ``limit`` characters with an ellipsis."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def render_svg(card: ShareCard) -> str:
    """Return the SVG document for ``card``."""
    rows = [
        {
            "marker": clip(row.marker, 6),
            "label": clip(row.label, MAX_LABEL),
            "value": clip(row.value, MAX_VALUE),
            "tone": row.tone,
            "y": HEADER_HEIGHT + index * ROW_HEIGHT,
            "stripe": index % 2 == 0,
        }
        for index, row in enumerate(card.rows)
    ]
    body_end = HEADER_HEIGHT + len(rows) * ROW_HEIGHT
    return render_to_string(
        "core/share_card.svg",
        {
            "width": CARD_WIDTH,
            "height": body_end + FOOTER_HEIGHT,
            "footer_y": body_end + 38,
            "title": clip(card.title, MAX_TITLE),
            "subtitle": clip(card.subtitle, MAX_SUBTITLE),
            "alt": card.alt_text,
            "rows": rows,
            "footer": clip(card.footer, 80),
            "row_height": ROW_HEIGHT,
        },
    )


def svg_response(card: ShareCard, *, download: bool = False) -> HttpResponse:
    """Return ``card`` as an SVG response, as a file when ``download`` is set.

    Never cached: the picture follows the page's data and its access rules.
    """
    response = HttpResponse(render_svg(card), content_type="image/svg+xml")
    response["Content-Security-Policy"] = SVG_CSP
    response["X-Content-Type-Options"] = "nosniff"
    add_never_cache_headers(response)
    if download:
        return as_download(response, export_filename(card.name, None, "svg"))
    return response
