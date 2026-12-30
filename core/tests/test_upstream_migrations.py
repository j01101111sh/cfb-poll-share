"""Tests that every app has one migration and no upstream change is missed."""

from importlib import import_module
from pathlib import Path

import pytest
from django.apps import AppConfig, apps
from django.conf import settings
from django.db.migrations.loader import MigrationLoader


def _names(directory: Path) -> set[str]:
    """Return the names of the migration files in ``directory``."""
    return {path.stem for path in directory.glob("[0-9]*.py")}


def _migrated_apps() -> list[AppConfig]:
    """Return the installed apps that ship a ``migrations`` directory."""
    return [
        config
        for config in apps.get_app_configs()
        if _names(Path(config.path) / "migrations")
    ]


def test_every_app_runs_one_migration() -> None:
    """``migrate`` runs exactly ``0001_initial`` for each app."""
    nodes = sorted(MigrationLoader(None).disk_migrations)
    labels = sorted({label for label, _ in nodes})
    assert nodes == [(label, "0001_initial") for label in labels]


@pytest.mark.parametrize("label", sorted(settings.MIGRATION_MODULES))
def test_overridden_app_has_no_new_upstream_migration(label: str) -> None:
    """The squashed file stands in for everything the installed package ships."""
    upstream = _names(Path(apps.get_app_config(label).path) / "migrations")
    folded = import_module(settings.MIGRATION_MODULES[label]).FOLDED
    assert upstream == set(folded), (
        f"{label}: upstream migrations changed; see docs/migrations.md"
    )


def test_other_apps_ship_a_single_migration() -> None:
    """An app that is not overridden must not need squashing."""
    several = {
        config.label: sorted(_names(Path(config.path) / "migrations"))
        for config in _migrated_apps()
        if config.label not in settings.MIGRATION_MODULES
        and len(_names(Path(config.path) / "migrations")) > 1
    }
    assert several == {}
