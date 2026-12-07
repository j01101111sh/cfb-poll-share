"""Tests for the CFBD fixture recorder; no real request is ever sent."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from types import TracebackType

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.services import runtime_settings, secret_settings
from stats.models import ApiCallLog
from stats.services import cfbd_recording
from stats.services.cfbd_client import JSONValue, ParamValue, build_client
from stats.services.cfbd_recording import RecordingSpec

pytestmark = pytest.mark.django_db

FROZEN = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _game(game_id: int, status: str, classification: str) -> JSONValue:
    """Return a minimal ``/games`` record."""
    return {
        "id": game_id,
        "status": status,
        "completed": status == "completed",
        "homeClassification": classification,
        "awayClassification": "fbs",
        "neutralSite": False,
    }


def test_build_specs_cost_fifteen_calls() -> None:
    """The recording plan matches the quota cost promised in the docs."""
    specs = cfbd_recording.build_specs(2025)
    assert len(specs) == 15
    assert len({s.name for s in specs}) == 15


def test_trim_keeps_one_of_each_variety_first() -> None:
    """A rare variety survives even when common records come first."""
    games: list[JSONValue] = [_game(i, "completed", "fbs") for i in range(10)]
    games.append(_game(99, "scheduled", "fcs"))
    spec = RecordingSpec(
        "g",
        "/games",
        group_of=lambda r: cfbd_recording.key_of(r, "id"),
        signature_of=lambda r: cfbd_recording.key_of(r, "status", "homeClassification"),
        groups=3,
    )
    kept = cfbd_recording.trim(games, spec)
    assert isinstance(kept, list)
    assert [g["id"] for g in kept if isinstance(g, dict)] == [0, 1, 99]


def test_trim_keeps_whole_groups_and_non_lists_unchanged() -> None:
    """All rows of a kept group stay together; ``/info`` is kept whole."""
    rows: list[JSONValue] = [{"team": t, "n": n} for t in "ABC" for n in range(2)]
    spec = RecordingSpec(
        "s",
        "/s",
        group_of=lambda r: cfbd_recording.key_of(r, "team"),
        groups=2,
    )
    kept = cfbd_recording.trim(rows, spec)
    assert kept == rows[:4]
    info: JSONValue = {"patronLevel": 0, "remainingCalls": 900}
    assert cfbd_recording.trim(info, spec) == info


def test_survey_reports_types_nulls_and_short_value_lists() -> None:
    """The survey exposes enumerations and nulls across the whole body."""
    body: JSONValue = [
        {"status": "completed", "spread": -3.5, "lines": [{"provider": "A"}]},
        {"status": "scheduled", "spread": None, "lines": []},
    ]
    result = cfbd_recording.survey(body)
    assert result["status"]["values"] == ["completed", "scheduled"]
    assert result["spread"]["nulls"] == 1
    assert result["spread"]["types"] == ["null", "number"]
    assert result["lines[].provider"]["count"] == 1


def test_survey_drops_long_value_lists() -> None:
    """Fields with many distinct values do not list them."""
    body: JSONValue = [{"id": i} for i in range(40)]
    assert "values" not in cfbd_recording.survey(body)["id"]


class _FakeSource:
    """A ``ResponseSource`` that answers from a table and counts calls."""

    def __init__(self) -> None:
        """Start with no calls."""
        self.calls: list[str] = []

    def get(
        self, endpoint: str, params: Mapping[str, ParamValue] | None = None
    ) -> JSONValue:
        """Return a two-record list, or an object for ``/info``."""
        self.calls.append(endpoint)
        if endpoint == "/info":
            return {"patronLevel": 0, "remainingCalls": 900}
        return [{"id": 1, "team": "A"}, {"id": 2, "team": "B"}]

    def __enter__(self) -> _FakeSource:
        """Return self."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Nothing to release."""


def test_record_all_writes_fixtures_and_manifest(tmp_path: Path) -> None:
    """Each spec writes one file and one manifest entry."""
    source = _FakeSource()
    recorded = cfbd_recording.record_all(source, 2025, tmp_path, now=lambda: FROZEN)
    assert len(source.calls) == len(recorded) == 15
    assert json.loads((tmp_path / "info.json").read_text()) == {
        "patronLevel": 0,
        "remainingCalls": 900,
    }
    manifest = json.loads((tmp_path / cfbd_recording.MANIFEST_NAME).read_text())
    assert manifest["season"] == 2025
    assert manifest["files"]["info"]["recorded_at"] == "2026-12-05T12:00:00+00:00"
    assert "remainingCalls" in manifest["files"]["info"]["fields"]


def test_record_all_only_keeps_other_manifest_entries(tmp_path: Path) -> None:
    """A partial re-run updates its files and keeps the rest of the manifest."""
    cfbd_recording.record_all(_FakeSource(), 2025, tmp_path)
    source = _FakeSource()
    cfbd_recording.record_all(source, 2025, tmp_path, only=frozenset({"info"}))
    assert source.calls == ["/info"]
    manifest = json.loads((tmp_path / cfbd_recording.MANIFEST_NAME).read_text())
    assert len(manifest["files"]) == 15


def test_command_dry_run_sends_nothing(tmp_path: Path) -> None:
    """``--dry-run`` lists the plan and writes nothing."""
    out = StringIO()
    call_command(
        "record_cfbd_fixtures",
        season=2025,
        dry_run=True,
        output_dir=tmp_path,
        stdout=out,
    )
    assert "15 CFBD calls." in out.getvalue()
    assert list(tmp_path.iterdir()) == []


def test_command_rejects_unknown_names() -> None:
    """A misspelled ``--only`` name is an error, not a silent no-op."""
    with pytest.raises(CommandError, match="Unknown fixture names"):
        call_command("record_cfbd_fixtures", season=2025, only="nope")


def test_command_without_key_explains_itself(tmp_path: Path) -> None:
    """No key means a clear error and no files."""
    runtime_settings.invalidate_cache()
    with pytest.raises(CommandError, match="No CFBD API key"):
        call_command("record_cfbd_fixtures", season=2025, output_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_command_records_through_the_logging_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run sends the bearer key, logs each call, and never writes the key."""
    secret_settings.set_secret("CFBD_API_KEY", "test-key-0123456789")
    runtime_settings.invalidate_cache()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Answer every request with a tiny valid body."""
        seen.append(request)
        body = [{"id": 1, "team": "A"}] if request.url.path != "/info" else {}
        return httpx.Response(200, json=body)

    original = build_client
    monkeypatch.setattr(
        "stats.management.commands.record_cfbd_fixtures.build_client",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    out = StringIO()
    call_command("record_cfbd_fixtures", season=2025, output_dir=tmp_path, stdout=out)
    assert len(seen) == 15
    assert seen[0].headers["Authorization"] == "Bearer test-key-0123456789"
    assert ApiCallLog.objects.count() == 15
    assert all("test-key" not in p.read_text() for p in tmp_path.iterdir())
    assert "Done: 15 calls" in out.getvalue()


def test_trim_always_keeps_matching_records_when_the_sample_is_full() -> None:
    """A record the sample must not lose survives even when many varieties compete.

    Regression for E5-20: more game varieties than the sample could hold pushed
    out the games with no score, which were the ones worth recording.
    """
    games: list[JSONValue] = [
        _game(i, "completed", "fbs" if i % 2 else "fcs") for i in range(30)
    ]
    games.append({"id": 99, "completed": True, "homePoints": None})
    spec = RecordingSpec(
        "g",
        "/games",
        group_of=lambda r: cfbd_recording.key_of(r, "id"),
        # Every game has its own signature, so only ``always_keep`` can save it.
        signature_of=lambda r: cfbd_recording.key_of(r, "id"),
        always_keep=lambda r: "homePoints" in r and r["homePoints"] is None,
        groups=4,
    )
    kept = cfbd_recording.trim(games, spec)
    assert isinstance(kept, list)
    assert 99 in [g["id"] for g in kept if isinstance(g, dict)]
