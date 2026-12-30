"""Tests that django-zeal is installed only where it can be imported.

The settings modules are loaded in a fresh interpreter, because zeal is decided
at import time.
"""

import json
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys

import pytest
from django.conf import settings

_HIDE_ZEAL = """
import importlib.util
_find_spec = importlib.util.find_spec
importlib.util.find_spec = lambda name, *a: None if name == "zeal" else _find_spec(name, *a)
"""

_REPORT = """
import json, sys, django
from django.conf import settings
django.setup()
print(json.dumps({
    "installed": "zeal" in settings.INSTALLED_APPS,
    "imported": "zeal" in sys.modules,
}))
"""


@pytest.mark.parametrize(
    ("module", "hide", "expected"),
    [("dev", False, True), ("dev", True, False), ("prod", False, False)],
)
def test_zeal_is_loaded_in_development_only(
    module: str, hide: bool, expected: bool
) -> None:
    """Production never imports zeal, and development copes without it."""
    env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "DJANGO_SETTINGS_MODULE": f"config.settings.{module}",
    }
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-c", (_HIDE_ZEAL if hide else "") + _REPORT],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(result.stdout.splitlines()[-1])
    assert report == {"installed": expected, "imported": expected}
