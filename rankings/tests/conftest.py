"""Fixtures for the rankings tests."""

import pytest
from django.core.cache import cache

from rankings.tests.support_points import World, build_world


@pytest.fixture
def points_world() -> World:
    """Create a season with three FBS teams, an FCS team and a yards stat."""
    return build_world()


@pytest.fixture(autouse=True)
def _clear_ranking_cache() -> None:
    """Start every rankings test with an empty cache so results are never reused."""
    cache.clear()
