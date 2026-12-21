"""Tests for the separate team-logos snapshot asset (#684)."""

import json
import tarfile
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django.fixtures import Settings

from stats.management.commands import seed_dev_data as seed_command
from stats.models import Team
from stats.services import sync_teams as teams_module
from stats.services import team_logos
from stats.services.snapshot_logos import (
    LOGOS_MANIFEST_NAME,
    export_logos,
    restore_logos,
)
from stats.services.snapshot_source import SnapshotError
from stats.tests.factories import TeamFactory
from stats.tests.test_seed_dev_data import _season_copy

pytestmark = [pytest.mark.django_db, pytest.mark.slow]

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(autouse=True)
def media_root(tmp_path: Path, settings: Settings) -> Path:
    """Point MEDIA_ROOT at a temporary directory."""
    root = tmp_path / "media"
    root.mkdir()
    settings.MEDIA_ROOT = root
    # Overriding a setting hides SETTINGS_MODULE, so set it again last.
    settings.SETTINGS_MODULE = "config.settings.test"
    return root


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Replace logo downloads (a network call) with a recorder that saves nothing."""
    fetched: list[int] = []

    def fake(team: Team, url: str) -> None:
        """Record the team whose logo would have been downloaded."""
        fetched.append(team.cfbd_id)

    monkeypatch.setattr(teams_module, "download_logo", fake)
    monkeypatch.setattr(team_logos, "download_logo", fake)
    return fetched


@pytest.fixture(autouse=True)
def no_logos_asset(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep release lookups off the network unless a test sets its own."""
    monkeypatch.setattr(seed_command, "find_logos_asset_url", lambda *a, **k: None)


def _team_with_logo(media_root: Path, cfbd_id: int) -> Team:
    """Create a team with a stored logo."""
    (media_root / "team-logos").mkdir(exist_ok=True)
    (media_root / "team-logos" / f"{cfbd_id}.png").write_bytes(PNG)
    return TeamFactory.create(cfbd_id=cfbd_id, logo_path=f"team-logos/{cfbd_id}.png")


def _logos_folder(folder: Path, logos: dict[str, str]) -> Path:
    """Write a logos folder with a manifest and a file per entry."""
    (folder / "logos").mkdir(parents=True)
    for relative in logos.values():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_bytes(PNG)
    (folder / LOGOS_MANIFEST_NAME).write_text(
        json.dumps({"logos": logos}), encoding="utf-8"
    )
    return folder


def test_export_writes_every_logo_into_one_archive(
    media_root: Path, tmp_path: Path
) -> None:
    """The tarball holds each team's logo and a manifest listing them."""
    _team_with_logo(media_root, 7)
    _team_with_logo(media_root, 8)
    TeamFactory.create(cfbd_id=9)  # no logo
    output = tmp_path / "out" / "cfbd-logos.tar.gz"
    assert export_logos(output) == 2
    with tarfile.open(output) as tar:
        assert {"logos/7.png", "logos/8.png"} <= set(tar.getnames())
        member = tar.extractfile(LOGOS_MANIFEST_NAME)
        assert member is not None
        assert json.loads(member.read())["logos"] == {
            "7": "logos/7.png",
            "8": "logos/8.png",
        }


def test_export_skips_missing_and_escaping_logos(
    media_root: Path, tmp_path: Path
) -> None:
    """A logo path that is missing or leaves MEDIA_ROOT is ignored."""
    TeamFactory.create(cfbd_id=1, logo_path="team-logos/1.png")
    TeamFactory.create(cfbd_id=2, logo_path="../secret.png")
    (media_root.parent / "secret.png").write_bytes(PNG)
    with pytest.raises(SnapshotError, match="No team"):
        export_logos(tmp_path / "out")


def test_restore_copies_the_file_and_sets_the_path(
    media_root: Path, tmp_path: Path
) -> None:
    """A restored logo is stored under MEDIA_ROOT and recorded on the team."""
    team = TeamFactory.create(cfbd_id=7)
    folder = _logos_folder(tmp_path / "logos", {"7": "logos/7.png"})
    assert restore_logos(folder) == 1
    team.refresh_from_db()
    assert team.logo_path == "team-logos/7.png"
    assert (media_root / "team-logos" / "7.png").read_bytes() == PNG


@pytest.mark.parametrize(
    "entry",
    [
        ("7", "../outside.png"),
        ("7", "logos/7.svg"),
        ("x", "logos/7.png"),
        ("99", "logos/7.png"),
    ],
)
def test_restore_skips_bad_entries(
    entry: tuple[str, str], media_root: Path, tmp_path: Path
) -> None:
    """Escaping paths, SVG, bad ids and unknown teams are skipped quietly."""
    TeamFactory.create(cfbd_id=7)
    folder = _logos_folder(tmp_path / "logos", {"7": "logos/7.png"})
    (tmp_path / "outside.png").write_bytes(PNG)
    (folder / "logos" / "7.svg").write_bytes(b"<svg/>")
    (folder / LOGOS_MANIFEST_NAME).write_text(
        json.dumps({"logos": {entry[0]: entry[1]}}), encoding="utf-8"
    )
    assert restore_logos(folder) == 0
    assert not (media_root / "team-logos").exists()


def test_restore_needs_a_valid_manifest(tmp_path: Path) -> None:
    """A folder without a logos manifest is an error."""
    with pytest.raises(SnapshotError, match="Cannot read"):
        restore_logos(tmp_path)


def _seed(*args: str) -> str:
    """Run seed_dev_data and return its output."""
    out = StringIO()
    call_command("seed_dev_data", *args, stdout=out, stderr=out)
    return out.getvalue()


def test_seeding_with_logos_restores_them(
    tmp_path: Path, logo_downloads: list[int]
) -> None:
    """--logos copies the archive's images after the seed, with no download."""
    folder = _season_copy(tmp_path, 2025)
    logos = _logos_folder(tmp_path / "logos", {"564521": "logos/564521.png"})
    output = _seed("--from", str(folder), "--logos", str(logos))
    assert "Restored 1 team logos." in output
    team = Team.objects.get(cfbd_id=564521)
    assert team.logo_path == "team-logos/564521.png"
    # A team the archive covers never reaches the CDN.
    assert 564521 not in logo_downloads


def test_a_release_with_a_logos_asset_restores_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """--release picks up cfbd-logos.tar.gz without a flag."""
    logos = _logos_folder(tmp_path / "logos", {"564521": "logos/564521.png"})
    snapshot = _season_copy(tmp_path, 2025)
    monkeypatch.setattr(
        seed_command,
        "list_release_assets",
        lambda spec, *, token=None: [
            seed_command.ReleaseAsset(2025, "cfbd-2025.tar.gz", str(snapshot))
        ],
    )
    monkeypatch.setattr(
        seed_command, "find_logos_asset_url", lambda *a, **k: str(logos)
    )
    output = _seed("--release", "me/snaps@t", "--all-seasons")
    assert "Restored 1 team logos." in output
    assert Team.objects.get(cfbd_id=564521).logo_path


def test_a_bad_logos_archive_only_warns(tmp_path: Path) -> None:
    """The seed is kept when the logos archive cannot be read."""
    folder = _season_copy(tmp_path, 2025)
    output = _seed("--from", str(folder), "--logos", str(tmp_path / "missing"))
    assert "Logos not restored" in output
    assert Team.objects.exists()


def test_export_command_writes_the_archive(media_root: Path, tmp_path: Path) -> None:
    """export_cfbd_logos reports the count; an empty store is an error."""
    out = StringIO()
    with pytest.raises(CommandError, match="No team"):
        call_command("export_cfbd_logos", "--output", str(tmp_path / "a"), stdout=out)
    _team_with_logo(media_root, 7)
    call_command(
        "export_cfbd_logos", "--output", str(tmp_path / "l.tar.gz"), stdout=out
    )
    assert "Wrote 1 logos" in out.getvalue()
