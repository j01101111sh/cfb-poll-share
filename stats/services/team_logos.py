"""Download team logos once and serve them from local storage.

The CSP allows images only from this site (``img-src 'self'``), so logos are
fetched by the sync, saved under ``MEDIA_ROOT`` and served by
``stats.views.team_logo``. Downloads are not CFBD calls and do not use quota.
"""

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx
from django.conf import settings

from stats.models import Team

logger = logging.getLogger(__name__)

LOGO_DIR = "team-logos"
# Only plain raster images are accepted. SVG is refused because it can carry
# script and would be served from this site's origin.
CONTENT_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_LOGO_BYTES = 512 * 1024
TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True, slots=True)
class LogoFile:
    """A stored logo ready to be served."""

    path: Path
    content_type: str


def _media_root() -> Path:
    """Return the resolved media directory."""
    return Path(settings.MEDIA_ROOT).resolve()


def download_logo(
    team: Team, url: str, *, transport: httpx.BaseTransport | None = None
) -> str | None:
    """Download ``url`` for ``team`` and return its path under ``MEDIA_ROOT``.

    Returns None, after logging, on any failure so one bad logo never fails a
    sync; the next sync tries again because ``Team.logo_path`` stays blank.
    Only https URLs, known image types and files up to ``MAX_LOGO_BYTES`` are
    accepted, and redirects are not followed.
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
                if len(body) > MAX_LOGO_BYTES:
                    logger.warning("Logo for team %s is too large", team.cfbd_id)
                    return None
    except httpx.HTTPError as exc:
        logger.warning(
            "Logo download for team %s failed: %s", team.cfbd_id, type(exc).__name__
        )
        return None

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
