"""Tests for seeding the dev database from recorded CFBD responses."""

import json
import shutil
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django.fixtures import Settings

from core.tests.support.cfbd_fixtures import CFBD_FIXTURES_DIR
from stats.management.commands import seed_dev_data as seed_command
from stats.models import ApiCallLog, Game, RawResponse, SyncRun, Team
from stats.services import raw_archive, seed_dev_data
from stats.services import sync_teams as teams_module
from stats.services.cfbd_types import JSONValue
from stats.services.snapshot_export import export_snapshot, export_snapshots
from stats.services.snapshot_fetch import ReleaseAsset
from stats.services.snapshot_source import MANIFEST_NAME, SnapshotError
from stats.tests.factories import ApiCallLogFactory, GameFactory

pytestmark = pytest.mark.django_db

# A made-up credential for tests; held in a constant so it is easy to spot.
CONFIGURED_VALUE = "ghp_configuredtoken0123456789"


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


def _season_copy(tmp_path: Path, season: int) -> Path:
    """Copy the committed recordings, retargeted at ``season``."""
    folder = tmp_path / f"snap-{season}"
    shutil.copytree(CFBD_FIXTURES_DIR, folder)
    manifest = json.loads((folder / MANIFEST_NAME).read_text("utf-8"))
    manifest["season"] = season
    for entry in manifest["files"].values():
        if "year" in entry["params"]:
            entry["params"]["year"] = season
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def test_several_sources_replay_oldest_season_first(tmp_path: Path) -> None:
    """Repeated --from runs one seed per snapshot, sorted by season."""
    newer, older = _season_copy(tmp_path, 2025), _season_copy(tmp_path, 2024)
    output = _run("--from", str(newer), "--from", str(older))
    assert list(SyncRun.objects.order_by("id").values_list("season", flat=True)) == [
        2024,
        2025,
    ]
    assert output.count("0 CFBD calls") == 2


def test_season_is_refused_with_several_sources(tmp_path: Path) -> None:
    """--season only makes sense for one snapshot."""
    one, two = _season_copy(tmp_path, 2024), _season_copy(tmp_path, 2025)
    with pytest.raises(CommandError, match="single"):
        _run("--from", str(one), "--from", str(two), "--season", "2025")


def _fake_release(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, seen: list[str | None]
) -> None:
    """Make the command's release lookup return local snapshot folders."""

    def fake(spec: str, *, token: str | None = None) -> list[ReleaseAsset]:
        """Record the token and return two per-season snapshots."""
        seen.append(token)
        return [
            ReleaseAsset(
                season, f"cfbd-{season}.tar.gz", str(_season_copy(tmp_path, season))
            )
            for season in (2024, 2025)
        ]

    monkeypatch.setattr(seed_command, "list_release_assets", fake)


def test_release_seeds_every_asset_with_the_named_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """--release fetches each season's asset and uses the token variable."""
    seen: list[str | None] = []
    _fake_release(monkeypatch, tmp_path, seen)
    monkeypatch.setenv("MY_TOKEN", "ghp_exampletoken0123456789")
    output = _run("--release", "me/snaps@t", "--token-env", "MY_TOKEN", "--all-seasons")
    assert seen == ["ghp_exampletoken0123456789"]
    assert output.count("succeeded") == 2
    assert ApiCallLog.objects.count() == 0


def test_a_configured_release_is_used_with_the_configured_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: Settings
) -> None:
    """With no source given, DEV_SEED_RELEASE and DEV_SEED_TOKEN apply."""
    seen: list[str | None] = []
    _fake_release(monkeypatch, tmp_path, seen)
    monkeypatch.setattr(seed_command, "seasons_to_sync", lambda: [2025, 2024])
    settings.DEV_SEED_RELEASE = "me/snaps@t"
    settings.DEV_SEED_TOKEN = CONFIGURED_VALUE
    # Set last: overriding other settings first hides SETTINGS_MODULE otherwise.
    settings.SETTINGS_MODULE = "config.settings.test"
    _run("--if-empty")
    assert seen == [CONFIGURED_VALUE]
    assert SyncRun.objects.count() == 2


def test_a_release_seeds_only_the_backfill_seasons(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CFBD_BACKFILL_SEASONS limits which of the release's seasons are seeded."""
    _fake_release(monkeypatch, tmp_path, [])
    monkeypatch.setattr(seed_command, "seasons_to_sync", lambda: [2025])
    output = _run("--release", "me/snaps@t")
    assert output.count("succeeded") == 1
    assert "Skipping 1 older season" in output
    assert list(SyncRun.objects.values_list("season", flat=True)) == [2025]


def test_a_release_without_a_wanted_season_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No snapshot for the wanted seasons names them and the override flag."""
    _fake_release(monkeypatch, tmp_path, [])
    monkeypatch.setattr(seed_command, "seasons_to_sync", lambda: [2030])
    with pytest.raises(CommandError, match="--all-seasons"):
        _run("--release", "me/snaps@t")


def test_a_configured_release_that_fails_falls_back_to_the_sample(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    """A release named by the setting is optional: the sample still seeds."""

    def broken(spec: str, *, token: str | None = None) -> list[ReleaseAsset]:
        """Fail like a 404 would."""
        raise SnapshotError("Release lookup failed with HTTP 404")

    monkeypatch.setattr(seed_command, "list_release_assets", broken)
    settings.DEV_SEED_RELEASE = "me/snaps@t"
    settings.SETTINGS_MODULE = "config.settings.test"
    _run("--if-empty")
    assert Game.objects.exists()


def test_an_explicit_release_that_fails_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A release named on the command line must not silently fall back."""

    def broken(spec: str, *, token: str | None = None) -> list[ReleaseAsset]:
        """Fail like a 404 would."""
        raise SnapshotError("Release lookup failed with HTTP 404")

    monkeypatch.setattr(seed_command, "list_release_assets", broken)
    with pytest.raises(CommandError, match="HTTP 404"):
        _run("--release", "me/snaps@t")
    assert not Game.objects.exists()


def test_release_and_from_cannot_be_combined(tmp_path: Path) -> None:
    """The two source kinds are exclusive."""
    with pytest.raises(CommandError, match="not both"):
        _run("--release", "me/snaps@t", "--from", str(tmp_path))


def test_several_seasons_export_one_archive_each(tmp_path: Path) -> None:
    """Each season becomes cfbd-<season>.tar.gz in the output folder."""
    manifest = json.loads((CFBD_FIXTURES_DIR / MANIFEST_NAME).read_text("utf-8"))
    entry = manifest["files"]["teams"]
    body = json.loads((CFBD_FIXTURES_DIR / "teams.json").read_text("utf-8"))
    for season in (2024, 2025):
        _archive(entry["endpoint"], {"year": season}, body)
    written = export_snapshots([2025, 2024], tmp_path / "out")
    assert sorted(p.name for p in written) == ["cfbd-2024.tar.gz", "cfbd-2025.tar.gz"]
    assert all(p.is_file() for p in written)


@pytest.mark.parametrize(
    ("seasons", "output", "message"),
    [
        ([2024, 2025], "x.tar.gz", "folder"),
        ([2025, 2025], "out", "more than once"),
    ],
)
def test_bad_multi_season_exports_are_refused(
    tmp_path: Path, seasons: list[int], output: str, message: str
) -> None:
    """A file output for several seasons, or a repeated season, is an error."""
    with pytest.raises(SnapshotError, match=message):
        export_snapshots(seasons, tmp_path / output)


def test_seed_shows_progress_without_control_characters() -> None:
    """The seed reports resources finished as plain lines when output is a file."""
    output = _run()
    assert "100%" in output
    assert "\x1b" not in output
    assert "\r" not in output


def test_export_shows_progress_and_keeps_it_out_of_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Export prints a progress line per file, and none of it reaches the logs."""
    manifest = json.loads((CFBD_FIXTURES_DIR / MANIFEST_NAME).read_text("utf-8"))
    entry = manifest["files"]["conferences"]
    body = json.loads((CFBD_FIXTURES_DIR / "conferences.json").read_text("utf-8"))
    _archive(entry["endpoint"], entry["params"], body)
    out = StringIO()
    with caplog.at_level("DEBUG"):
        call_command(
            "export_cfbd_snapshot",
            "--season",
            "2025",
            "--output",
            str(tmp_path / "snap.tar.gz"),
            stdout=out,
        )
    assert "100%" in out.getvalue()
    assert "\x1b" not in out.getvalue()
    assert "[#" not in caplog.text


def test_seeding_restores_logos_from_the_snapshot(
    tmp_path: Path, settings: Settings
) -> None:
    """A snapshot's logos land in MEDIA_ROOT and on the team, offline."""
    settings.MEDIA_ROOT = tmp_path / "media"
    # Overriding a setting resets SETTINGS_MODULE, so set it again last.
    settings.SETTINGS_MODULE = "config.settings.test"
    folder = _season_copy(tmp_path, 2025)
    (folder / "logos").mkdir()
    (folder / "logos" / "564521.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 8)
    manifest = json.loads((folder / MANIFEST_NAME).read_text("utf-8"))
    manifest["logos"] = {"564521": "logos/564521.png"}
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    _run("--from", str(folder))
    team = Team.objects.get(cfbd_id=564521)
    assert team.logo_path == "team-logos/564521.png"
    assert (tmp_path / "media" / team.logo_path).is_file()
