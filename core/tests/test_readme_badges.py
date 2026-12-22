"""Tests for the badges at the top of the README and the docs home page."""

from pathlib import Path

import pytest
from django.conf import settings

PAGES = ("README.md", "docs/index.md")


@pytest.mark.parametrize("page", PAGES)
def test_license_badge_is_static_and_matches_license(page: str) -> None:
    """The license badge needs no GitHub lookup and names the LICENSE file's license."""
    root = Path(settings.BASE_DIR)
    text = (root / page).read_text(encoding="utf-8")

    assert (root / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    assert "[![License: MIT](https://img.shields.io/badge/license-MIT-blue)]" in text
    # shields.io shows "inaccessible" when its own GitHub API call fails.
    assert "img.shields.io/github/" not in text
