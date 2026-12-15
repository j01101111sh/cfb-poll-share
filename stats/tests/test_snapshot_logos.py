"""Tests for carrying team logos inside snapshots (#684)."""

import json
import shutil
import tarfile
from pathlib import Path

import pytest
from pytest_django.fixtures import Settings

from stats.models import Team
from stats.services import raw_archive
from stats.services.snapshot_export import export_snapshot
from stats.services.snapshot_logos import collect_logos, restore_logos
from stats.services.snapshot_source import MANIFEST_NAME
from stats.tests.factories import ApiCallLogFactory, TeamFactory, TeamSeasonFactory

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(autouse=True)
def media_root(tmp_path: Path, settings: Settings) -> Path:
    """Point MEDIA_ROOT at a temporary directory."""
    root = tmp_path / "media"
    root.mkdir()
    settings.MEDIA_ROOT = root
    return root


def _team_with_logo(media_root: Path, cfbd_id: int, season: int | None) -> Team:
    """Create a team with a stored logo, in ``season`` when given."""
    (media_root / "team-logos").mkdir(exist_ok=True)
    (media_root / "team-logos" / f"{cfbd_id}.png").write_bytes(PNG)
    team = TeamFactory.create(cfbd_id=cfbd_id, logo_path=f"team-logos/{cfbd_id}.png")
    if season is not None:
        TeamSeasonFactory.create(team=team, season__year=season)
    return team


def test_collect_copies_only_the_seasons_teams(
    media_root: Path, tmp_path: Path
) -> None:
    """A team that did not play the season has no logo in its snapshot."""
    _team_with_logo(media_root, 1, 2025)
    _team_with_logo(media_root, 2, 2024)
    folder = tmp_path / "snap"
    folder.mkdir()
    assert collect_logos(2025, folder) == {"1": "logos/1.png"}
    assert (folder / "logos" / "1.png").read_bytes() == PNG
    assert not (folder / "logos" / "2.png").exists()


def test_collect_skips_missing_and_escaping_logos(
    media_root: Path, tmp_path: Path
) -> None:
    """A logo path that is missing or leaves MEDIA_ROOT is ignored."""
    for cfbd_id, path in ((1, "team-logos/1.png"), (2, "../secret.png")):
        team = TeamFactory.create(cfbd_id=cfbd_id, logo_path=path)
        TeamSeasonFactory.create(team=team, season__year=2025)
    (media_root.parent / "secret.png").write_bytes(PNG)
    folder = tmp_path / "snap"
    folder.mkdir()
    assert collect_logos(2025, folder) == {}


def test_export_writes_logos_into_the_archive(media_root: Path, tmp_path: Path) -> None:
    """The tarball holds the logo file and the manifest lists it."""
    _team_with_logo(media_root, 7, 2025)
    params = {"year": 2025}
    call = ApiCallLogFactory.create(endpoint="/teams", params=params)
    raw_archive.record(call, params, b"[]")
    output = tmp_path / "snap.tar.gz"
    export_snapshot(2025, output)
    with tarfile.open(output) as tar:
        assert "logos/7.png" in tar.getnames()
        member = tar.extractfile(MANIFEST_NAME)
        assert member is not None
        assert json.loads(member.read())["logos"] == {"7": "logos/7.png"}


def _snapshot(folder: Path, logos: dict[str, str]) -> Path:
    """Write a snapshot folder with a logos map and a logo file per entry."""
    (folder / "logos").mkdir(parents=True)
    for relative in logos.values():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(PNG)
    manifest = {"season": 2025, "files": {}, "logos": logos}
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def test_restore_copies_the_file_and_sets_the_path(
    media_root: Path, tmp_path: Path
) -> None:
    """A restored logo is served from MEDIA_ROOT and recorded on the team."""
    team = TeamFactory.create(cfbd_id=7)
    folder = _snapshot(tmp_path / "snap", {"7": "logos/7.png"})
    assert restore_logos(folder) == 1
    team.refresh_from_db()
    assert team.logo_path == "team-logos/7.png"
    assert (media_root / "team-logos" / "7.png").read_bytes() == PNG


def test_restore_replaces_an_older_logo(media_root: Path, tmp_path: Path) -> None:
    """A later snapshot wins over a logo that is already stored."""
    _team_with_logo(media_root, 7, None)
    folder = _snapshot(tmp_path / "snap", {"7": "logos/7.png"})
    (folder / "logos" / "7.png").write_bytes(PNG + b"new")
    restore_logos(folder)
    assert (media_root / "team-logos" / "7.png").read_bytes() == PNG + b"new"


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
    folder = _snapshot(tmp_path / "snap", {"7": "logos/7.png"})
    (tmp_path / "outside.png").write_bytes(PNG)
    (folder / "logos" / "7.svg").write_bytes(b"<svg/>")
    data = json.loads((folder / MANIFEST_NAME).read_text("utf-8"))
    data["logos"] = {entry[0]: entry[1]}
    (folder / MANIFEST_NAME).write_text(json.dumps(data), encoding="utf-8")
    assert restore_logos(folder) == 0
    assert not (media_root / "team-logos").exists()


def test_restore_ignores_a_snapshot_without_logos(tmp_path: Path) -> None:
    """Older snapshots have no logos key and seed as before."""
    folder = tmp_path / "snap"
    folder.mkdir()
    (folder / MANIFEST_NAME).write_text('{"files": {}}', encoding="utf-8")
    assert restore_logos(folder) == 0
    shutil.rmtree(folder)
    assert restore_logos(folder) == 0
