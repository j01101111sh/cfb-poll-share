"""Tests that the user model is created before anything that depends on it."""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

FIRST_USER_MIGRATION = ("accounts", "0001_initial")
DOMAIN_APPS: tuple[str, ...] = ("core", "accounts", "stats", "rankings", "predictions")
# Directories that hold third-party or generated code, not ours.
IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "htmlcov",
        ".ruff_cache",
        # Dev container state: the pre-commit cache holds third-party sources.
        ".data",
    }
)
# Direct references to Django's default user model. Written with escaped dots so
# that this file does not match its own patterns.
DEFAULT_USER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"contrib\.auth\.models import (?:[\w, (]*\b)?User\b"),
    re.compile(r"contrib\.auth\.models\.User\b"),
    re.compile(r"""["']auth\.User["']"""),
)


def _full_plan() -> list[tuple[str, str]]:
    """Return every migration, in the order ``migrate`` applies it to an empty DB."""
    executor = MigrationExecutor(connection)
    targets = executor.loader.graph.leaf_nodes()
    plan = executor.migration_plan(targets, clean_start=True)
    return [(migration.app_label, migration.name) for migration, _ in plan]


@pytest.mark.django_db
def test_user_migration_is_the_first_project_migration() -> None:
    """``accounts.0001`` runs before every other project app migration."""
    plan = _full_plan()
    first = plan.index(FIRST_USER_MIGRATION)
    earlier_project = [node for node in plan[:first] if node[0] in DOMAIN_APPS]
    assert earlier_project == []


@pytest.mark.django_db
def test_user_migration_runs_before_admin() -> None:
    """The admin log's foreign key is created after the user table exists."""
    plan = _full_plan()
    first = plan.index(FIRST_USER_MIGRATION)
    admin_nodes = [index for index, node in enumerate(plan) if node[0] == "admin"]
    assert admin_nodes
    assert min(admin_nodes) > first


def _project_source_files() -> list[Path]:
    """Return every Python file and template in the repo that we wrote."""
    base_dir = Path(settings.BASE_DIR)
    return [
        path
        for path in base_dir.rglob("*")
        if path.suffix in {".py", ".html"}
        and path.is_file()
        and not IGNORED_DIRS.intersection(path.relative_to(base_dir).parts)
    ]


def test_no_code_references_the_default_user_model() -> None:
    """Nothing imports or names ``auth.User``; code goes through the setting."""
    offenders = [
        str(path)
        for path in _project_source_files()
        if any(
            pattern.search(path.read_text(encoding="utf-8"))
            for pattern in DEFAULT_USER_PATTERNS
        )
    ]
    assert offenders == []


def test_reference_patterns_catch_direct_imports() -> None:
    """The patterns above do match the references they are meant to forbid."""
    samples = [
        "from django.contrib.auth" + ".models import User",
        "from django.contrib.auth" + ".models import Group, User",
        "django.contrib.auth" + ".models.User.objects",
        "ForeignKey('auth" + ".User')",
    ]
    for sample in samples:
        assert any(pattern.search(sample) for pattern in DEFAULT_USER_PATTERNS)
    assert not any(
        pattern.search("from django.contrib.auth" + ".models import AnonymousUser")
        for pattern in DEFAULT_USER_PATTERNS
    )
