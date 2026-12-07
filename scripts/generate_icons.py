"""Regenerate the PNG and ICO site icons from the goalpost mark.

Run from the repo root:

    uv run python scripts/generate_icons.py

``static/icons/icon.svg`` is the source of truth for the browser tab icon, which
follows the light or dark theme. Pillow cannot read SVG, so this script redraws
the same geometry (a 64x64 grid) for the fixed-colour PNG and ICO files, using
the light-theme colours of ``frontend/src/styles/main.css``.
"""

import logging
from pathlib import Path

from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

OUT = Path(__file__).resolve().parent.parent / "static" / "icons"
TILE = "#0b4c92"  # --color-brand (light)
POST = "#fcfcfc"  # --color-brand-ink (light)
BALL = "#b07100"  # --color-warning (light)
SUPERSAMPLE = 4  # draw large, then downscale for smooth edges


def draw_icon(size: int, *, rounded: bool, mark_scale: float = 1.0) -> Image.Image:
    """Draw the icon at ``size`` px.

    ``rounded`` clips the tile to a rounded square; otherwise it bleeds to the
    edges (apple-touch and maskable icons, which the OS crops). ``mark_scale``
    shrinks the goalpost inside the tile to keep it in a maskable safe zone.
    """
    big = size * SUPERSAMPLE
    unit = big / 64
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if rounded:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), 14 * unit, fill=TILE)
    else:
        draw.rectangle((0, 0, big, big), fill=TILE)

    def pt(x: float, y: float) -> tuple[float, float]:
        """Map a point on the 64-grid into the scaled mark."""
        return (
            (32 + (x - 32) * mark_scale) * unit,
            (32 + (y - 32) * mark_scale) * unit,
        )

    width = 6 * mark_scale * unit
    half = width / 2

    def line(a: tuple[float, float], b: tuple[float, float]) -> None:
        """Draw a round-capped line between two grid points."""
        (x1, y1), (x2, y2) = pt(*a), pt(*b)
        draw.line((x1, y1, x2, y2), fill=POST, width=round(width))
        for x, y in ((x1, y1), (x2, y2)):
            draw.ellipse((x - half, y - half, x + half, y + half), fill=POST)

    line((17, 11), (17, 28))
    line((47, 11), (47, 28))
    line((32, 43), (32, 55))
    (cx, cy), r = pt(32, 28), 15 * mark_scale * unit
    draw.arc((cx - r, cy - r, cx + r, cy + r), 0, 180, fill=POST, width=round(width))
    bx, by = pt(32, 22)
    br = 5 * mark_scale * unit
    draw.ellipse((bx - br, by - br, bx + br, by + br), fill=BALL)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    """Write every PNG and the multi-size ICO."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    jobs = {
        "apple-touch-icon.png": (180, False, 0.9),
        "icon-192.png": (192, True, 1.0),
        "icon-512.png": (512, True, 1.0),
        "icon-maskable-512.png": (512, False, 0.7),
    }
    for name, (size, rounded, scale) in jobs.items():
        draw_icon(size, rounded=rounded, mark_scale=scale).save(OUT / name)
        logger.info("wrote %s", name)
    ico_sizes = [16, 32, 48]
    largest = draw_icon(256, rounded=True)
    largest.save(OUT / "favicon.ico", sizes=[(s, s) for s in ico_sizes])
    logger.info("wrote favicon.ico")


if __name__ == "__main__":
    main()
