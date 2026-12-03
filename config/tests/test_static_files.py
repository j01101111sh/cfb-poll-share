"""Tests that WhiteNoise serves collected static files as E2-01 requires."""

import json
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.test import RequestFactory
from pytest_django.fixtures import Settings
from whitenoise.middleware import WhiteNoiseMiddleware

from config.tests.test_settings import VALID_PROD_ENV

BASE_DIR = Path(settings.BASE_DIR)
PROD_STATIC_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
# WhiteNoise's "forever" for files whose names carry a content hash.
FAR_FUTURE = "max-age=315360000, public, immutable"


def _not_found(request: HttpRequest) -> HttpResponse:
    """Stand in for the rest of the stack when WhiteNoise does not answer."""
    return HttpResponse(status=404)


@pytest.fixture
def collected(settings: Settings, tmp_path: Path) -> Callable[[str], HttpResponseBase]:
    """Collect the admin's static files with the prod storage into a temp dir.

    Returns a function that requests one static path through a fresh
    WhiteNoise middleware, as gunicorn would serve it in the image.
    """
    settings.STATIC_ROOT = tmp_path
    # Only app static files, so the test does not depend on a frontend build.
    settings.STATICFILES_DIRS = []
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": PROD_STATIC_STORAGE},
    }
    settings.DEBUG = False
    # The test settings turn autorefresh on; the image serves a fixed set of files.
    settings.WHITENOISE_AUTOREFRESH = False
    call_command("collectstatic", interactive=False, verbosity=0)
    middleware = WhiteNoiseMiddleware(_not_found)
    factory = RequestFactory()

    def fetch(path: str) -> HttpResponseBase:
        """Return WhiteNoise's response for ``path``, asking for gzip."""
        request = factory.get(path, headers={"accept-encoding": "gzip"})
        response = middleware(request)
        assert isinstance(response, HttpResponseBase)
        return response

    return fetch


def _hashed_name(static_root: Path, name: str) -> str:
    """Return the content-hashed name collectstatic recorded for ``name``."""
    manifest = json.loads((static_root / "staticfiles.json").read_text())
    return str(manifest["paths"][name])


def test_whitenoise_runs_right_after_security_middleware() -> None:
    """WhiteNoise answers static requests before sessions or auth do any work."""
    middleware = settings.MIDDLEWARE
    security = middleware.index("django.middleware.security.SecurityMiddleware")
    assert middleware[security + 1] == "whitenoise.middleware.WhiteNoiseMiddleware"


def test_static_root_is_inside_the_project() -> None:
    """``collectstatic`` writes to ``staticfiles/``, which git and Docker ignore."""
    assert Path(settings.STATIC_ROOT) == BASE_DIR / "staticfiles"


def test_prod_uses_compressed_manifest_storage() -> None:
    """Prod settings store static files hashed and compressed for WhiteNoise."""
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; from django.conf import settings; django.setup(); "
            "print(settings.STORAGES['staticfiles']['BACKEND'])",
        ],
        cwd=BASE_DIR,
        env={
            **os.environ,
            **VALID_PROD_ENV,
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == PROD_STATIC_STORAGE


def test_hashed_file_is_cached_forever_and_compressed(
    collected: Callable[[str], HttpResponseBase], settings: Settings
) -> None:
    """A content-hashed file gets far-future cache headers and gzip encoding."""
    hashed = _hashed_name(Path(settings.STATIC_ROOT), "admin/css/base.css")
    assert hashed != "admin/css/base.css"
    response = collected(f"/static/{hashed}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == FAR_FUTURE
    assert response.headers["Content-Encoding"] == "gzip"


def test_unhashed_file_is_not_cached_forever(
    collected: Callable[[str], HttpResponseBase],
) -> None:
    """The original name can change content, so it gets only a short max-age."""
    response = collected("/static/admin/css/base.css")
    assert response.status_code == 200
    assert "immutable" not in response.headers["Cache-Control"]
