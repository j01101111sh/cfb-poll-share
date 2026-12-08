"""Tests for the generated configuration reference."""

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from config.env import env
from config.runtime_settings import RUNTIME_SETTINGS
from core.management.commands import generate_config_reference
from core.services.config_reference import render_config_reference


def test_reference_lists_every_registered_variable() -> None:
    """Each registered variable appears once, with its description."""
    text = render_config_reference()
    for var in env.variables:
        assert text.count(f"| `{var.name}` |") == 1
        assert " ".join(var.description.split()).replace("|", "\\|") in text


def test_runtime_settings_are_flagged_as_admin_overridable() -> None:
    """Only runtime settings say yes in the admin override column."""
    rows = {
        line.split("|")[1].strip(" `"): [c.strip() for c in line.split("|")[2:-1]]
        for line in render_config_reference().splitlines()
        if line.startswith("| `")
    }
    runtime = {setting.key for setting in RUNTIME_SETTINGS}
    for name, cells in rows.items():
        assert (cells[3] == "yes") == (name in runtime)
    assert rows["PREDICTIVE_LEADERBOARD_MIN_GRADED"][1] == "`10` friends, `25` public"


def test_secret_defaults_are_not_printed() -> None:
    """A secret's default never reaches the document."""
    row = next(
        line
        for line in render_config_reference().splitlines()
        if line.startswith("| `SECRET_KEY`")
    )
    assert "*(secret)*" in row
    assert "django-insecure" not in row


def test_committed_reference_is_current() -> None:
    """The committed file matches the registry (what CI checks)."""
    call_command("generate_config_reference", "--check", stdout=StringIO())


def test_check_fails_when_file_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--check`` errors on a stale file and leaves it alone."""
    path = tmp_path / "configuration.md"
    path.write_text("old", encoding="utf-8")
    monkeypatch.setattr(generate_config_reference, "REFERENCE_PATH", path)
    with pytest.raises(CommandError, match="out of date"):
        call_command("generate_config_reference", "--check", stdout=StringIO())
    assert path.read_text(encoding="utf-8") == "old"


def test_generate_writes_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``--check`` the command writes the rendered reference."""
    path = tmp_path / "configuration.md"
    monkeypatch.setattr(generate_config_reference, "REFERENCE_PATH", path)
    call_command("generate_config_reference", stdout=StringIO())
    assert path.read_text(encoding="utf-8") == render_config_reference()
