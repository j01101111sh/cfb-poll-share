"""Tests that django-debug-toolbar is installed for development only.

The settings modules are loaded in a fresh interpreter, because the toolbar is
decided at import time and the running test settings never include it.
"""

import json
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.test import RequestFactory, override_settings

from config.dev_toolbar import show_toolbar

BASE_DIR = Path(settings.BASE_DIR)
TOOLBAR = "debug_toolbar.middleware.DebugToolbarMiddleware"
CSP = "django.middleware.csp.ContentSecurityPolicyMiddleware"

# Run before Django loads, to stand in for the release image, which lacks the package.
_HIDE_PACKAGE = """
import importlib.util
_find_spec = importlib.util.find_spec
importlib.util.find_spec = lambda name, *a: None if name == "debug_toolbar" else _find_spec(name, *a)
"""

_REPORT = """
import json, django
from django.conf import settings
django.setup()
from django.urls import Resolver404, resolve
try:
    resolve("/__debug__/render_panel/")
    routed = True
except Resolver404:
    routed = False
print(json.dumps({
    "apps": list(settings.INSTALLED_APPS),
    "middleware": list(settings.MIDDLEWARE),
    "routed": routed,
}))
"""


def _load(module: str, *, hide_package: bool = False, **env: str) -> dict[str, Any]:
    """Load ``config.settings.<module>`` in a subprocess and report on it.

    Args:
        module: Settings module name, such as ``dev``.
        hide_package: Make ``debug_toolbar`` look uninstalled.
        env: Extra environment variables for the subprocess.
    """
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "DEBUG_TOOLBAR": "true",
        "DJANGO_SETTINGS_MODULE": f"config.settings.{module}",
        **env,
    }
    script = (_HIDE_PACKAGE if hide_package else "") + _REPORT
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-c", script],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout.splitlines()[-1])


def test_dev_settings_install_the_toolbar_after_the_csp_middleware() -> None:
    """Dev installs the app, the URLs and the middleware, just inside CSP."""
    loaded = _load("dev")
    assert "debug_toolbar" in loaded["apps"]
    assert loaded["middleware"].index(TOOLBAR) == loaded["middleware"].index(CSP) + 1
    assert loaded["routed"] is True


@pytest.mark.parametrize(
    ("module", "hide_package", "env"),
    [
        ("dev", False, {"DEBUG_TOOLBAR": "false"}),
        ("dev", True, {}),
        ("test", False, {}),
        ("prod", False, {}),
    ],
)
def test_toolbar_is_absent_otherwise(
    module: str, hide_package: bool, env: dict[str, str]
) -> None:
    """Turned off, not importable, or not development: nothing is installed."""
    loaded = _load(module, hide_package=hide_package, **env)
    assert "debug_toolbar" not in loaded["apps"]
    assert TOOLBAR not in loaded["middleware"]
    assert loaded["routed"] is False


@pytest.mark.parametrize("debug", [True, False])
def test_toolbar_shows_to_any_address_only_with_debug_on(debug: bool) -> None:
    """A Docker or forwarded address sees the toolbar, but never without DEBUG."""
    request = RequestFactory().get("/", REMOTE_ADDR="172.18.0.1")
    with override_settings(DEBUG=debug):
        assert show_toolbar(request) is debug


def test_toolbar_is_a_development_dependency_only() -> None:
    """The package is reachable from ``dev`` but is not a runtime dependency."""
    project = tomllib.loads((BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    groups = project["dependency-groups"]
    assert any(d.startswith("django-debug-toolbar") for d in groups["devserver"])
    assert {"include-group": "devserver"} in groups["dev"]
    assert not any("debug-toolbar" in d for d in project["project"]["dependencies"])
