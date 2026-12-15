"""Tests for finding a snapshot in a folder, an archive or at an https URL."""

import io
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest

from stats.services.snapshot_fetch import (
    extract,
    list_release_assets,
    open_snapshot,
    read_token,
)
from stats.services.snapshot_source import MANIFEST_NAME, SnapshotError, SnapshotSource
from stats.tests.test_snapshot_source import make_snapshot

# A made-up credential for tests.
EXAMPLE_VALUE = "ghp_exampletoken0123456789"


def _snapshot(folder: Path) -> Path:
    """Build a one-file snapshot in ``folder``."""
    folder.mkdir()
    return make_snapshot(folder, {"t": ("/teams", {"year": 2025}, [{"id": 1}])})


def _zip(folder: Path, target: Path) -> Path:
    """Zip the files of ``folder`` into ``target``."""
    with zipfile.ZipFile(target, "w") as zf:
        for path in folder.iterdir():
            zf.write(path, path.name)
    return target


def _tar(folder: Path, target: Path, prefix: str = "") -> Path:
    """Write ``folder`` into a ``.tar.gz`` under an optional top-level folder."""
    with tarfile.open(target, "w:gz") as tf:
        for path in folder.iterdir():
            tf.add(path, arcname=f"{prefix}{path.name}")
    return target


def test_a_folder_is_used_in_place(tmp_path: Path) -> None:
    """A folder with a manifest opens without copying."""
    folder = _snapshot(tmp_path / "snap")
    with open_snapshot(str(folder)) as found:
        assert found == folder


@pytest.mark.parametrize("kind", ["zip", "tar", "tar-nested"])
def test_archives_unpack_by_content(tmp_path: Path, kind: str) -> None:
    """Zip and tar.gz open, even under a top-level folder or with no suffix."""
    folder = _snapshot(tmp_path / "snap")
    archive = tmp_path / "download"
    if kind == "zip":
        _zip(folder, archive)
    else:
        _tar(folder, archive, "snapshot/" if kind == "tar-nested" else "")
    with open_snapshot(str(archive)) as found:
        assert SnapshotSource(found).get("/teams", {"year": 2025}) == [{"id": 1}]
    assert not found.exists()


def test_unsafe_archive_members_are_refused(tmp_path: Path) -> None:
    """A tar member that climbs out of the target is rejected."""
    archive = tmp_path / "bad.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("../evil.json")
        info.size = 2
        tf.addfile(info, io.BytesIO(b"[]"))
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(SnapshotError, match="unsafe"):
        extract(archive, target)
    assert not (tmp_path / "evil.json").exists()


def test_a_zip_with_a_traversal_name_is_refused(tmp_path: Path) -> None:
    """A zip entry that climbs out of the target is rejected."""
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../evil.json", "[]")
    with pytest.raises(SnapshotError, match="unsafe"):
        extract(archive, tmp_path)


def test_a_tar_link_is_refused(tmp_path: Path) -> None:
    """Symlinks in an archive are not followed or created."""
    archive = tmp_path / "link.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("a.json")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(SnapshotError, match="link"):
        extract(archive, tmp_path)


def test_a_url_download_sends_the_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An https URL is fetched with the bearer token from the named variable."""
    folder = _snapshot(tmp_path / "snap")
    payload = _zip(folder, tmp_path / "snap.zip").read_bytes()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Record the request and serve the archive."""
        seen.append(request)
        return httpx.Response(200, content=payload)

    monkeypatch.setenv("SNAP_TOKEN", "ghp_exampletoken0123456789")
    with open_snapshot(
        "https://example.test/asset",
        auth_env="SNAP_TOKEN",
        transport=httpx.MockTransport(handler),
    ) as found:
        assert (found / MANIFEST_NAME).is_file()
    assert seen[0].headers["Authorization"] == "Bearer ghp_exampletoken0123456789"
    assert seen[0].headers["Accept"] == "application/octet-stream"


def test_plain_http_is_refused(tmp_path: Path) -> None:
    """Only https URLs are downloaded."""
    with pytest.raises(SnapshotError, match="https"), open_snapshot("http://x.test/a"):
        pass


def test_a_failed_download_names_the_status_not_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 404 gives a hint about the token and never echoes it."""
    monkeypatch.setenv("SNAP_TOKEN", "ghp_exampletoken0123456789")
    transport = httpx.MockTransport(lambda _: httpx.Response(404))
    with (
        pytest.raises(SnapshotError, match="HTTP 404") as info,
        open_snapshot("https://x.test/a", auth_env="SNAP_TOKEN", transport=transport),
    ):
        pass
    assert "ghp_" not in str(info.value)


def test_a_named_but_unset_token_variable_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Naming a variable that is not set fails early."""
    monkeypatch.delenv("NOPE_TOKEN", raising=False)
    with pytest.raises(SnapshotError, match="NOPE_TOKEN"):
        read_token("NOPE_TOKEN")
    assert read_token(None) is None


def test_a_missing_path_is_an_error(tmp_path: Path) -> None:
    """A path that does not exist is reported."""
    with (
        pytest.raises(SnapshotError, match="does not exist"),
        open_snapshot(str(tmp_path / "nope")),
    ):
        pass


def _release_payload(*names: str) -> dict[str, object]:
    """Return a GitHub release body with one asset per name."""
    return {
        "assets": [
            {"name": n, "url": f"https://api.github.com/assets/{i}"}
            for i, n in enumerate(names)
        ]
    }


def test_release_assets_are_filtered_and_sorted_by_season(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only cfbd-<year>.tar.gz assets count, oldest season first, with the token sent."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Record the request and serve a release."""
        seen.append(request)
        return httpx.Response(
            200,
            json=_release_payload(
                "cfbd-2026.tar.gz", "notes.txt", "cfbd-2021.tar.gz", "cfbd-24.tar.gz"
            ),
        )

    assets = list_release_assets(
        "me/snaps@snapshot-v1",
        token=EXAMPLE_VALUE,
        transport=httpx.MockTransport(handler),
    )
    assert [a.season for a in assets] == [2021, 2026]
    assert seen[0].url.path == "/repos/me/snaps/releases/tags/snapshot-v1"
    assert seen[0].headers["Authorization"] == "Bearer ghp_exampletoken0123456789"


@pytest.mark.parametrize("spec", ["nope", "a/b", "a/b@", "a b/c@d"])
def test_a_malformed_release_spec_is_refused(spec: str) -> None:
    """The spec must look like owner/repo@tag."""
    with pytest.raises(SnapshotError, match="owner/repo@tag"):
        list_release_assets(spec)


def test_a_release_with_no_snapshots_is_an_error() -> None:
    """A release with no matching asset cannot seed anything."""
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json=_release_payload("readme.md"))
    )
    with pytest.raises(SnapshotError, match="no cfbd-"):
        list_release_assets("me/snaps@t", transport=transport)


def test_a_missing_release_hints_at_the_token() -> None:
    """A 404 on a private repo usually means a missing token."""
    transport = httpx.MockTransport(lambda _: httpx.Response(404))
    with pytest.raises(SnapshotError, match=r"HTTP 404.*token"):
        list_release_assets("me/snaps@t", transport=transport)


def test_find_logos_asset_url_returns_the_logos_asset_or_none() -> None:
    """The logos asset is found by name; a release without it gives None."""
    from stats.services.snapshot_fetch import find_logos_asset_url

    def handler(_: httpx.Request) -> httpx.Response:
        """Answer with one season asset and the logos asset."""
        return httpx.Response(
            200,
            json={
                "assets": [
                    {"name": "cfbd-2025.tar.gz", "url": "https://x/1"},
                    {"name": "cfbd-logos.tar.gz", "url": "https://x/2"},
                ]
            },
        )

    found = find_logos_asset_url("me/s@t", transport=httpx.MockTransport(handler))
    assert found == "https://x/2"
    without = httpx.MockTransport(lambda _: httpx.Response(200, json={"assets": []}))
    assert find_logos_asset_url("me/s@t", transport=without) is None
