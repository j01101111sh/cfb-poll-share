"""Tests that no upstream migration change is missed."""

from importlib import import_module
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings


def _names(directory: Path) -> set[str]:
    """Return the names of the migration files in ``directory``."""
    return {path.stem for path in directory.glob("[0-9]*.py")}


@pytest.mark.parametrize("label", sorted(settings.MIGRATION_MODULES))
def test_overridden_app_has_no_new_upstream_migration(label: str) -> None:
    """The squashed file stands in for everything the installed package ships."""
    upstream = _names(Path(apps.get_app_config(label).path) / "migrations")
    folded = import_module(settings.MIGRATION_MODULES[label]).FOLDED
    assert upstream == set(folded), (
        f"{label}: upstream migrations changed; see docs/migrations.md"
    )


def test_other_installed_packages_ship_a_single_migration() -> None:
    """A third-party app that is not overridden must not need squashing."""
    several = {
        config.label: sorted(_names(Path(config.path) / "migrations"))
        for config in apps.get_app_configs()
        if "site-packages" in Path(config.path).parts
        and config.label not in settings.MIGRATION_MODULES
        and len(_names(Path(config.path) / "migrations")) > 1
    }
    assert several == {}
