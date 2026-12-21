"""Tests for the generated per-stat range table in docs/data-quality.md."""

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from stats.management.commands import generate_stat_range_reference as command
from stats.services.stat_definition_specs import load_specs
from stats.services.stat_range_reference import (
    BEGIN_MARKER,
    END_MARKER,
    render_table,
    replace_table,
)
from stats.services.stat_ranges import KEY_RANGES, RANGES, out_of_range, range_for

# Validating the definitions file builds model rows, which needs the database.
pytestmark = pytest.mark.django_db


def test_range_for_prefers_the_key_override() -> None:
    """A key override wins over the unit range, and a plain key uses the unit's."""
    assert range_for("points", "team.sp_rating") == KEY_RANGES["team.sp_rating"]
    assert range_for("points", "team.points_per_game") == RANGES["points"]
    assert range_for("points") == RANGES["points"]


def test_out_of_range_uses_range_for() -> None:
    """SP+ may be negative; the same value is out of range for a plain points stat."""
    assert not out_of_range("points", -20, "team.sp_rating")
    assert out_of_range("points", -20, "team.kicking_points")


def test_table_has_one_row_per_definition() -> None:
    """Every stat definition appears once, with its effective range and source."""
    table = render_table().splitlines()
    rows = table[2:]
    assert len(rows) == len(load_specs())
    by_key = {row.split("|")[1].strip(" `"): row for row in rows}
    assert "| key override |" in by_key["team.sp_rating"]
    assert "| -100 | 100 |" in by_key["team.sp_rating"]
    assert by_key["team.win_pct"].endswith("| unit default |")


def test_replace_table_requires_markers() -> None:
    """A document without the markers is refused."""
    with pytest.raises(ValueError, match="markers"):
        replace_table("no markers here")
    with pytest.raises(ValueError, match="markers"):
        replace_table(f"{END_MARKER}\n{BEGIN_MARKER}")


def test_replace_table_is_idempotent() -> None:
    """Replacing twice gives the same text, and surrounding text is kept."""
    document = f"before\n{BEGIN_MARKER}\nstale\n{END_MARKER}\nafter\n"
    once = replace_table(document)
    assert once.startswith("before\n")
    assert once.endswith("after\n")
    assert "stale" not in once
    assert replace_table(once) == once


def test_checked_in_document_is_up_to_date() -> None:
    """The command's --check passes on the committed docs/data-quality.md."""
    out = StringIO()
    call_command("generate_stat_range_reference", "--check", stdout=out)
    assert "up to date" in out.getvalue()


def test_command_writes_and_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale document fails --check, is rewritten, then passes."""
    path = tmp_path / "data-quality.md"
    path.write_text(f"{BEGIN_MARKER}\nstale\n{END_MARKER}\n", encoding="utf-8")
    monkeypatch.setattr(command, "DOCUMENT_PATH", path)
    with pytest.raises(CommandError, match="out of date"):
        call_command("generate_stat_range_reference", "--check")
    call_command("generate_stat_range_reference", stdout=StringIO())
    assert "team.sp_rating" in path.read_text(encoding="utf-8")
    call_command("generate_stat_range_reference", "--check", stdout=StringIO())
    out = StringIO()
    call_command("generate_stat_range_reference", stdout=out)
    assert "already up to date" in out.getvalue()


def test_command_refuses_a_document_without_markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing marker is reported as a command error."""
    path = tmp_path / "data-quality.md"
    path.write_text("nothing", encoding="utf-8")
    monkeypatch.setattr(command, "DOCUMENT_PATH", path)
    with pytest.raises(CommandError, match="markers"):
        call_command("generate_stat_range_reference")
