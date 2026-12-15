"""Find a snapshot on disk, in an archive, or at an https URL.

``open_snapshot`` yields a folder holding ``recorded_manifest.json``. Archives
are unpacked into a temporary folder that is removed afterwards. The access
token for a private URL is read from the environment variable the caller names,
registered for log redaction and never logged.
"""

import logging
import os
import re
import shutil
import tarfile
import tempfile
import zipfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

import httpx

from core.log.redaction import register_secret
from stats.services.snapshot_source import MANIFEST_NAME, SnapshotError

logger = logging.getLogger(__name__)

# Guards against a runaway download or an archive bomb.
MAX_DOWNLOAD_BYTES: Final = 512 * 1024 * 1024
MAX_UNPACKED_BYTES: Final = 2 * 1024 * 1024 * 1024
_TIMEOUT_SECONDS: Final = 60.0
_ZIP_MAGIC: Final = b"PK\x03\x04"
_GZIP_MAGIC: Final = b"\x1f\x8b"


def read_token(env_name: str | None) -> str | None:
    """Return the token held in environment variable ``env_name``, if one is named.

    Raises:
        SnapshotError: If the variable is named but empty or unset.
    """
    if env_name is None or env_name == "":
        return None
    token = os.environ.get(env_name, "")
    if not token:
        raise SnapshotError(f"Environment variable {env_name} is not set")
    register_secret(token)
    return token


_RELEASE_RE: Final = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+)@(?P<tag>[\w./-]+)$")
_ASSET_RE: Final = re.compile(r"^cfbd-(?P<season>\d{4})\.tar\.gz$")
_GITHUB_API: Final = "https://api.github.com"
LOGOS_ASSET_NAME: Final = "cfbd-logos.tar.gz"


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    """One per-season snapshot attached to a GitHub release."""

    season: int
    name: str
    # The API URL; a private asset is only downloadable through it.
    url: str


def _release_items(
    spec: str, token: str | None, transport: httpx.BaseTransport | None
) -> list[object]:
    """Return the raw asset entries of the release named by ``spec``.

    Raises:
        SnapshotError: On a malformed spec or an HTTP error.
    """
    match = _RELEASE_RE.match(spec)
    if match is None:
        raise SnapshotError("A release must look like owner/repo@tag")
    headers = {"Accept": "application/vnd.github+json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    url = f"{_GITHUB_API}/repos/{match['repo']}/releases/tags/{match['tag']}"
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS, transport=transport) as client:
            response = client.get(url, headers=headers)
    except httpx.HTTPError as error:
        raise SnapshotError(f"Release lookup failed: {type(error).__name__}") from error
    if response.status_code != httpx.codes.OK:
        raise SnapshotError(
            f"Release lookup failed with HTTP {response.status_code}"
            + (
                " (is the token valid?)"
                if response.status_code in {401, 403, 404}
                else ""
            )
        )
    payload = response.json()
    raw = payload.get("assets", []) if isinstance(payload, dict) else []
    return list(raw)


def list_release_assets(
    spec: str,
    *,
    token: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[ReleaseAsset]:
    """Return the ``cfbd-<season>.tar.gz`` assets of a release, oldest season first.

    Args:
        spec: ``owner/repo@tag``.
        token: A GitHub token that can read the repository, for a private one.
        transport: An httpx transport; tests pass a ``MockTransport``.

    Raises:
        SnapshotError: On a malformed spec, an HTTP error, or no matching asset.
    """
    assets = [
        ReleaseAsset(int(found["season"]), item["name"], item["url"])
        for item in _release_items(spec, token, transport)
        if isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and isinstance(item.get("url"), str)
        and (found := _ASSET_RE.match(item["name"]))
    ]
    if not assets:
        raise SnapshotError("The release has no cfbd-<season>.tar.gz assets")
    return sorted(assets, key=lambda asset: asset.season)


def find_logos_asset_url(
    spec: str,
    *,
    token: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str | None:
    """Return the API URL of the release's ``cfbd-logos.tar.gz``, or None.

    Raises:
        SnapshotError: On a malformed spec or an HTTP error.
    """
    for item in _release_items(spec, token, transport):
        if isinstance(item, dict) and item.get("name") == LOGOS_ASSET_NAME:
            url = item.get("url")
            if isinstance(url, str):
                return url
    return None


def download(
    url: str,
    destination: Path,
    *,
    token: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Download ``url`` to ``destination``.

    Only https is accepted. The token is sent as a bearer header and asks for
    the raw bytes, which is what a GitHub release asset needs; httpx drops the
    header if a redirect leaves the original host.

    Raises:
        SnapshotError: On a non-https URL, an HTTP error or an oversized file.
    """
    if not url.startswith("https://"):
        raise SnapshotError("Snapshot URLs must use https")
    headers = {"Accept": "application/octet-stream"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    written = 0
    try:
        with (
            httpx.Client(
                follow_redirects=True, timeout=_TIMEOUT_SECONDS, transport=transport
            ) as client,
            client.stream("GET", url, headers=headers) as response,
        ):
            if response.status_code != httpx.codes.OK:
                raise SnapshotError(
                    f"Download failed with HTTP {response.status_code}"
                    + (
                        " (is the token valid?)"
                        if response.status_code in {401, 403, 404}
                        else ""
                    )
                )
            with destination.open("wb") as out:
                for chunk in response.iter_bytes():
                    written += len(chunk)
                    if written > MAX_DOWNLOAD_BYTES:
                        raise SnapshotError(
                            "Snapshot is larger than the download limit"
                        )
                    out.write(chunk)
    except httpx.HTTPError as error:
        # Not str(error): a URL with credentials in it must not reach the log.
        raise SnapshotError(f"Download failed: {type(error).__name__}") from error


def _safe_name(name: str) -> bool:
    """Return whether an archive member name stays inside the target folder."""
    path = PurePosixPath(name)
    return not path.is_absolute() and ".." not in path.parts and "\\" not in name


def extract(archive: Path, target: Path) -> None:
    """Unpack a ``.zip`` or ``.tar.gz`` (detected by content) into ``target``.

    Raises:
        SnapshotError: On an unknown format, an unsafe member name, a link, or
            more unpacked data than ``MAX_UNPACKED_BYTES``.
    """
    with archive.open("rb") as handle:
        magic = handle.read(4)
    if magic.startswith(_ZIP_MAGIC):
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if not all(_safe_name(i.filename) for i in infos):
                raise SnapshotError("Archive has an unsafe file name")
            if sum(i.file_size for i in infos) > MAX_UNPACKED_BYTES:
                raise SnapshotError("Archive unpacks to more than the limit")
            for info in infos:
                destination = (target / info.filename).resolve()
                if not destination.is_relative_to(target.resolve()):
                    raise SnapshotError("Archive has an unsafe file name")
                if info.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, destination.open("wb") as out:
                    shutil.copyfileobj(src, out)
    elif magic.startswith(_GZIP_MAGIC):
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            if not all(_safe_name(m.name) for m in members):
                raise SnapshotError("Archive has an unsafe file name")
            if any(m.issym() or m.islnk() for m in members):
                raise SnapshotError("Archive contains a link")
            if sum(m.size for m in members) > MAX_UNPACKED_BYTES:
                raise SnapshotError("Archive unpacks to more than the limit")
            tf.extractall(target, filter="data")
    else:
        raise SnapshotError("Snapshot must be a folder, .zip or .tar.gz")


def _find_manifest_dir(root: Path, marker: str = MANIFEST_NAME) -> Path:
    """Return the folder under ``root`` (at most two levels down) holding ``marker``."""
    for pattern in (marker, f"*/{marker}"):
        found = sorted(root.glob(pattern))
        if found:
            return found[0].parent
    raise SnapshotError(f"No {marker} found in the snapshot")


@contextmanager
def open_snapshot(
    location: str,
    *,
    auth_env: str | None = None,
    token: str | None = None,
    marker: str = MANIFEST_NAME,
    transport: httpx.BaseTransport | None = None,
) -> Generator[Path]:
    """Yield a folder holding the snapshot at ``location``.

    ``location`` is a folder, a ``.zip`` or ``.tar.gz`` file, or an https URL
    to one of those. Temporary files are removed on exit. The bearer token is
    the one in environment variable ``auth_env``, or ``token`` when given.
    ``marker`` is the file that marks the snapshot's folder; the logos archive
    uses its own.
    """
    token = token if token is not None else read_token(auth_env)
    work = Path(tempfile.mkdtemp(prefix="cfb-snapshot-"))
    try:
        if location.startswith(("https://", "http://")):
            archive = work / "download"
            logger.info("Downloading a snapshot")
            download(location, archive, token=token, transport=transport)
        else:
            archive = Path(location).expanduser()
            if archive.is_dir():
                yield _find_manifest_dir(archive, marker)
                return
            if not archive.is_file():
                raise SnapshotError(f"{location} does not exist")
        unpacked = work / "unpacked"
        unpacked.mkdir()
        extract(archive, unpacked)
        yield _find_manifest_dir(unpacked, marker)
    finally:
        shutil.rmtree(work, ignore_errors=True)
