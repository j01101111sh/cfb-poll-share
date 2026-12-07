"""Tests for the snapshot source: the file-backed stand-in for the CFBD client."""

import json
from pathlib import Path

import pytest

from stats.services.snapshot_source import (
    MANIFEST_NAME,
    SnapshotError,
    SnapshotSource,
    normalize_endpoint,
)


def make_snapshot(
    folder: Path, files: dict[str, tuple[str, dict[str, object], object]]
) -> Path:
    """Write a snapshot folder; each file maps name to (endpoint, params, body)."""
    manifest: dict[str, object] = {"season": 2025, "files": {}}
    listed = {}
    for name, (endpoint, params, body) in files.items():
        (folder / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
        listed[name] = {"endpoint": endpoint, "params": params}
    manifest["files"] = listed
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def test_a_recorded_request_returns_its_body(tmp_path: Path) -> None:
    """The body is found by endpoint and params, in any key order."""
    make_snapshot(
        tmp_path,
        {"g": ("/games", {"year": 2025, "seasonType": "regular"}, [{"id": 1}])},
    )
    source = SnapshotSource(tmp_path)
    got = source.get("/games", {"seasonType": "regular", "year": 2025})
    assert got == [{"id": 1}]
    assert source.season == 2025
    assert len(source) == 1
    assert source.misses == []


def test_slashes_and_none_params_are_normalised(tmp_path: Path) -> None:
    """``stats/season`` matches ``/stats/season``, and ``None`` params are dropped."""
    make_snapshot(tmp_path, {"s": ("stats/season", {"year": 2025}, [1])})
    source = SnapshotSource(tmp_path)
    assert source.get("/stats/season", {"year": 2025, "week": None}) == [1]
    assert normalize_endpoint("teams") == "/teams"


def test_an_unrecorded_request_is_empty_and_remembered(tmp_path: Path) -> None:
    """A miss answers with an empty list instead of failing the run."""
    make_snapshot(tmp_path, {"g": ("/games", {"year": 2025}, [{"id": 1}])})
    source = SnapshotSource(tmp_path)
    assert source.get("/games", {"year": 2025, "week": 9}) == []
    assert source.misses == ["/games {'year': 2025, 'week': 9}"]


def test_a_missing_manifest_is_an_error(tmp_path: Path) -> None:
    """A folder without a manifest is not a snapshot."""
    with pytest.raises(SnapshotError, match="recorded_manifest"):
        SnapshotSource(tmp_path)


def test_a_manifest_name_cannot_leave_the_folder(tmp_path: Path) -> None:
    """A file name with ``..`` is rejected before anything is read."""
    folder = tmp_path / "snap"
    folder.mkdir()
    (tmp_path / "secret.json").write_text("[]", encoding="utf-8")
    (folder / MANIFEST_NAME).write_text(
        json.dumps({"files": {"../secret": {"endpoint": "/x", "params": {}}}}),
        encoding="utf-8",
    )
    with pytest.raises(SnapshotError, match="outside"):
        SnapshotSource(folder)


def test_a_manifest_with_no_files_is_an_error(tmp_path: Path) -> None:
    """An empty ``files`` object is refused."""
    (tmp_path / MANIFEST_NAME).write_text(json.dumps({"files": {}}), encoding="utf-8")
    with pytest.raises(SnapshotError, match="no files"):
        SnapshotSource(tmp_path)
