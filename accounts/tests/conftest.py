"""Fixtures shared by the accounts tests."""

from collections.abc import Generator

import pytest
from django.core.cache import cache
from pytest_django.fixtures import Settings

from accounts.services.first_admin import forget_admin_seen

SETUP_REDIRECT_MIDDLEWARE = "accounts.middleware.setup_redirect.SetupRedirectMiddleware"


@pytest.fixture(autouse=True)
def clean_cache() -> Generator[None]:
    """Empty the cache around each test so failure counters never leak."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def layout_manifest(recorded_manifest: None) -> None:
    """Let every accounts page render without ``npm run build``."""


@pytest.fixture(autouse=True)
def fresh_admin_memory() -> Generator[None]:
    """Forget the in-process "an admin exists" flag around each test."""
    forget_admin_seen()
    yield
    forget_admin_seen()


@pytest.fixture
def setup_redirect(settings: Settings) -> None:
    """Switch the setup redirect middleware on, as it is in production."""
    settings.MIDDLEWARE = [*settings.MIDDLEWARE, SETUP_REDIRECT_MIDDLEWARE]
