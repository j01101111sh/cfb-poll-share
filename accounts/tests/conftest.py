"""Fixtures shared by the accounts tests."""

from collections.abc import Generator

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clean_cache() -> Generator[None]:
    """Empty the cache around each test so failure counters never leak."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def layout_manifest(recorded_manifest: None) -> None:
    """Let every accounts page render without ``npm run build``."""
