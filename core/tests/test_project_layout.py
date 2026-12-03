"""Tests that the project scaffold matches the layout rules in CLAUDE.md."""

import re
from io import StringIO
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.core.management import call_command

DOMAIN_APPS: tuple[str, ...] = ("core", "accounts", "stats", "rankings", "predictions")
REQUIRED_PACKAGES: tuple[str, ...] = (
    "models",
    "views",
    "services",
    "tasks",
    "tests",
    "migrations",
)
# The product name, normalised to lowercase letters and digits only.
PRODUCT_NAME = "cfbpollshare"
# Directories that hold third-party or generated code, not ours.
IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", "htmlcov", ".ruff_cache"}
)


def _normalise(name: str) -> str:
    """Return ``name`` lowercased with everything but letters and digits removed."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _project_python_paths() -> list[Path]:
    """Return every Python package and module path in the repo, relative to it."""
    base_dir = Path(settings.BASE_DIR)
    return [
        path.relative_to(base_dir)
        for path in base_dir.rglob("*")
        if not IGNORED_DIRS.intersection(path.relative_to(base_dir).parts)
        and (path.suffix == ".py" or (path / "__init__.py").is_file())
    ]


@pytest.mark.parametrize("app_label", DOMAIN_APPS)
def test_domain_app_is_installed(app_label: str) -> None:
    """Each domain app is registered in ``INSTALLED_APPS``."""
    assert apps.is_installed(app_label)


@pytest.mark.parametrize("app_label", DOMAIN_APPS)
@pytest.mark.parametrize("package", REQUIRED_PACKAGES)
def test_domain_app_has_required_package(app_label: str, package: str) -> None:
    """Each domain app has every required sub-package, each with an ``__init__``."""
    app_path = Path(apps.get_app_config(app_label).path)
    assert (app_path / package / "__init__.py").is_file()


def test_no_python_name_contains_product_name() -> None:
    """No package or module name contains the product name."""
    offenders = [
        str(path)
        for path in _project_python_paths()
        if any(PRODUCT_NAME in _normalise(part) for part in path.parts)
    ]
    assert offenders == []


def test_normalise_strips_separators() -> None:
    """The name check catches the product name whatever separators it uses."""
    assert PRODUCT_NAME in _normalise("CFB_Poll-Share.py")


def test_system_check_passes_without_warnings() -> None:
    """``manage.py check`` reports no errors or warnings."""
    output = StringIO()
    call_command("check", fail_level="WARNING", stdout=output)
    assert "no issues" in output.getvalue()
