"""Helpers for tests that render the base layout or its partials."""

import re
from pathlib import Path

# Recorded Vite manifest, so pages render without running `npm run build`.
FRONTEND_MANIFEST = Path(__file__).parent.parent / "fixtures" / "frontend_manifest.json"


def squash(html: str) -> str:
    """Collapse whitespace so assertions ignore how djLint wraps attributes.

    Runs of whitespace become one space, and whitespace next to a tag
    boundary disappears.
    """
    html = re.sub(r"\s+", " ", html)
    return re.sub(r"\s*(<|>)\s*", r"\1", html).strip()
