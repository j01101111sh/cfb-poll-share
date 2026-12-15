"""Download team logos once and serve them from local storage.

The CSP allows images only from this site (``img-src 'self'``), so logos are
fetched by the sync, saved under ``MEDIA_ROOT`` and served by
``stats.views.team_logo``. Downloads are not CFBD calls and do not use quota.
"""

import io
import logging
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

import httpx
from django.conf import settings
from PIL import Image

from stats.models import Team

logger = logging.getLogger(__name__)

LOGO_DIR = "team-logos"
# True while a seed that will restore logos from an archive is replaying.
_downloads_paused: ContextVar[bool] = ContextVar("logo_downloads_paused", default=False)


@contextmanager
def pause_logo_downloads() -> Generator[None]:
    """Make the teams sync skip logo downloads inside the ``with`` block.

    Seeding uses it when a logos archive will be restored afterwards, so the
    replayed teams sync does not fetch from the CDN what the archive holds.
    """
    token = _downloads_paused.set(True)
    try:
        yield
    finally:
        _downloads_paused.reset(token)


def logo_downloads_paused() -> bool:
    """Return whether logo downloads are paused in this context."""
    return _downloads_paused.get()


# Only plain raster images are accepted. SVG is refused because it can carry
# script and would be served from this site's origin.
CONTENT_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
# Stored logos are at most this big. A larger download is downscaled to fit.
MAX_LOGO_BYTES = 512 * 1024
# Hard cap on what is downloaded at all, so a bad URL cannot fill memory.
MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024
# Longest edge, in pixels, that a downscaled logo is shrunk toward.
MAX_LOGO_EDGE = 512
MIN_LOGO_EDGE = 64
IMAGE_FORMATS: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
    "image/gif": "GIF",
}
TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class LogoFile:
    """A stored logo ready to be served."""

    path: Path
    content_type: str


def _media_root() -> Path:
    """Return the resolved media directory."""
    return Path(settings.MEDIA_ROOT).resolve()


def _shrink(body: bytes, content_type: str) -> bytes | None:
    """Return ``body`` re-encoded to fit ``MAX_LOGO_BYTES``, or None if it can't.

    The image is halved in steps from ``MAX_LOGO_EDGE`` until it fits. Any
    decoding problem (corrupt data, decompression bomb) gives None.
    """
    try:
        with Image.open(io.BytesIO(body)) as image:
            image.load()
            edge = MAX_LOGO_EDGE
            while edge >= MIN_LOGO_EDGE:
                copy = image.copy()
                copy.thumbnail((edge, edge))
                out = io.BytesIO()
                copy.save(out, format=IMAGE_FORMATS[content_type], optimize=True)
                if out.tell() <= MAX_LOGO_BYTES:
                    return out.getvalue()
                edge //= 2
    except OSError, ValueError, Image.DecompressionBombError:
        return None
    return None


def download_logo(
    team: Team, url: str, *, transport: httpx.BaseTransport | None = None
) -> str | None:
    """Download ``url`` for ``team`` and return its path under ``MEDIA_ROOT``.

    Returns None, after logging, on any failure so one bad logo never fails a
    sync; the next sync tries again because ``Team.logo_path`` stays blank.
    Only https URLs, known image types and files up to ``MAX_DOWNLOAD_BYTES`` are
    accepted, and redirects are not followed. A file over ``MAX_LOGO_BYTES`` is
    downscaled to fit; one that cannot be is skipped (no logo is shown).
    """
    if not url.startswith("https://"):
        logger.warning("Skipping logo for team %s: not an https URL", team.cfbd_id)
        return None
    try:
        with (
            httpx.Client(
                timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=transport
            ) as http,
            http.stream("GET", url) as response,
        ):
            if response.status_code != httpx.codes.OK:
                logger.warning(
                    "Logo for team %s returned HTTP %d",
                    team.cfbd_id,
                    response.status_code,
                )
                return None
            content_type = (
                response.headers.get("content-type", "").split(";")[0].strip().lower()
            )
            extension = CONTENT_TYPES.get(content_type)
            if extension is None:
                logger.warning(
                    "Logo for team %s has unsupported type %r",
                    team.cfbd_id,
                    content_type,
                )
                return None
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_DOWNLOAD_BYTES:
                    logger.warning(
                        "Logo for team %s is over the %d byte download limit",
                        team.cfbd_id,
                        MAX_DOWNLOAD_BYTES,
                    )
                    return None
    except httpx.HTTPError as exc:
        logger.warning(
            "Logo download for team %s failed: %s", team.cfbd_id, type(exc).__name__
        )
        return None

    if len(body) > MAX_LOGO_BYTES:
        shrunk = _shrink(bytes(body), content_type)
        if shrunk is None:
            logger.warning(
                "Logo for team %s is %d bytes and could not be downscaled",
                team.cfbd_id,
                len(body),
            )
            return None
        logger.info(
            "Downscaled logo for team %s from %d to %d bytes",
            team.cfbd_id,
            len(body),
            len(shrunk),
        )
        body = bytearray(shrunk)

    relative = f"{LOGO_DIR}/{team.cfbd_id}{extension}"
    directory = _media_root() / LOGO_DIR
    directory.mkdir(parents=True, exist_ok=True)
    # Write then rename, so a reader never sees half a file.
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        handle.write(body)
    Path(handle.name).replace(_media_root() / relative)
    return relative


def logo_file(team: Team) -> LogoFile | None:
    """Return the stored logo for ``team``, or None if there is none.

    A path that escapes ``MEDIA_ROOT`` or a missing file also gives None.
    """
    if not team.logo_path:
        return None
    root = _media_root()
    path = (root / team.logo_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    for content_type, extension in CONTENT_TYPES.items():
        if path.suffix == extension:
            return LogoFile(path, content_type)
    return None
