"""Tests for seeding the dev database from recorded CFBD responses."""

import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django.fixtures import Settings

from core.tests.support.cfbd_fixtures import CFBD_FIXTURES_DIR
from stats.models import ApiCallLog, Game, RawResponse, SyncRun, Team
from stats.services import raw_archive, seed_dev_data
from stats.services import sync_teams as teams_module
from stats.services.cfbd_types import JSONValue
from stats.services.snapshot_export import export_snapshot
from stats.services.snapshot_source import MANIFEST_NAME, SnapshotError
from stats.tests.factories import ApiCallLogFactory, GameFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace logo downloads (a network call) with a no-op."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


def _run(*args: str) -> str:
    """Run ``seed_dev_data`` and return what it printed."""
    out = StringIO()
    call_command("seed_dev_data", *args, stdout=out)
    return out.getvalue()


def test_the_default_seed_loads_the_recordings_with_no_cfbd_calls() -> None:
    """Teams, games and stats arrive, and nothing is logged as an API call."""
    output = _run()
    run = SyncRun.objects.get()
    assert run.status == SyncRun.Status.SUCCEEDED
    assert Team.objects.exists()
    assert Game.objects.exists()
    assert ApiCallLog.objects.count() == 0
    assert "0 CFBD calls" in output


def test_seeding_twice_with_force_changes_nothing() -> None:
    """A second seed upserts the same rows."""
    _run()
    games = Game.objects.count()
    _run("--force")
    assert Game.objects.count() == games


def test_it_refuses_a_database_that_has_games() -> None:
    """A populated database needs ``--force``."""
    GameFactory.create()
    with pytest.raises(CommandError, match="--force"):
        _run()
    assert not SyncRun.objects.exists()


def test_if_empty_is_a_quiet_success_on_a_populated_database() -> None:
    """``--if-empty`` is for automation and never fails on existing data."""
    GameFactory.create()
    assert "nothing to seed" in _run("--if-empty")
    assert not SyncRun.objects.exists()


def test_it_refuses_production_settings(settings: Settings) -> None:
    """Only the dev and test settings may seed."""
    settings.SETTINGS_MODULE = "config.settings.prod"
    with pytest.raises(CommandError, match="Refusing to seed"):
        _run("--force")
    with pytest.raises(seed_dev_data.SeedRefusedError):
        seed_dev_data.check_allowed(force=True)


def test_a_snapshot_with_no_season_needs_one(tmp_path: Path) -> None:
    """Without a season in the manifest, ``--season`` is required."""
    (tmp_path / "t.json").write_text("[]", encoding="utf-8")
    (tmp_path / MANIFEST_NAME).write_text(
        json.dumps({"files": {"t": {"endpoint": "/teams", "params": {}}}}),
        encoding="utf-8",
    )
    with pytest.raises(SnapshotError, match="--season"):
        seed_dev_data.seed(tmp_path)


def test_the_committed_recordings_cover_every_resource() -> None:
    """The default folder has the manifest the seed needs."""
    assert (CFBD_FIXTURES_DIR / MANIFEST_NAME).is_file()


def _archive(endpoint: str, params: dict[str, object], body: JSONValue) -> None:
    """Store ``body`` in the raw archive as if a sync had fetched it."""
    call = ApiCallLogFactory.create(endpoint=endpoint, params=params)
    raw_archive.record(call, params, json.dumps(body).encode())  # ty: ignore[invalid-argument-type]  # params are query values


def test_an_exported_snapshot_round_trips(tmp_path: Path) -> None:
    """Export from the archive, then seed from the file into a clean database."""
    for name in ("conferences", "teams"):
        manifest = json.loads((CFBD_FIXTURES_DIR / MANIFEST_NAME).read_text("utf-8"))
        entry = manifest["files"][name]
        body = json.loads((CFBD_FIXTURES_DIR / f"{name}.json").read_text("utf-8"))
        _archive(entry["endpoint"], entry["params"], body)
    assert RawResponse.objects.count() == 2
    output = tmp_path / "snap.tar.gz"
    assert export_snapshot(2025, output) == 2

    ApiCallLog.objects.all().delete()
    assert _run("--from", str(output)).count("0 CFBD calls") == 1
    assert Team.objects.exists()
    assert ApiCallLog.objects.count() == 0


def test_export_with_an_empty_archive_is_an_error(tmp_path: Path) -> None:
    """Nothing archived means nothing to export."""
    with pytest.raises(CommandError, match="holds nothing"):
        call_command(
            "export_cfbd_snapshot", "--season", "2025", "--output", str(tmp_path / "o")
        )
