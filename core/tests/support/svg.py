"""Helpers for reading the SVG cards in tests (#496)."""

from xml.etree import ElementTree  # nosec B405  # parses only SVG our own templates just rendered

SVG_NS = "{http://www.w3.org/2000/svg}"


def parse_svg(content: bytes | str) -> ElementTree.Element:
    """Return the root element of an SVG the app rendered."""
    return ElementTree.fromstring(content)  # nosec B314  # our own output, never user-supplied XML


def svg_texts(content: bytes | str) -> list[str]:
    """Return every text string drawn in an SVG."""
    return [t.text or "" for t in parse_svg(content).iter(f"{SVG_NS}text")]
