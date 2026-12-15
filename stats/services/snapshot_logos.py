"""Carry team logos inside snapshots (#684).

Logos are image files under ``MEDIA_ROOT``, not CFBD responses, so a snapshot
stores them beside the JSON bodies in a ``logos/`` folder and lists them in the
manifest's ``logos`` object (CFBD team id to relative path). Seeding copies
them back and sets ``Team.logo_path``, so a seeded database shows logos with no
network call. Snapshots without the ``logos`` key still seed as before.
"""

import json
import logging
import shutil
from pathlib import Path
from typing import Final

from django.conf import settings

from stats.models import Team
from stats.services.snapshot_source import MANIFEST_NAME
from stats.services.team_logos import CONTENT_TYPES, LOGO_DIR, MAX_LOGO_BYTES

logger = logging.getLogger(__name__)

SNAPSHOT_LOGO_DIR: Final = "logos"
MANIFEST_KEY: Final = "logos"


def _media_root() -> Path:
    """Return the resolved media directory."""
    return Path(settings.MEDIA_ROOT).resolve()


def collect_logos(season: int, folder: Path) -> dict[str, str]:
    """Copy the logos of ``season``'s teams into ``folder`` and map them.

    Only teams with a season row for ``season`` are included, so a logo is not
    repeated in snapshots of seasons the team did not play. A missing or
    oversized file is skipped. Returns CFBD team id to path inside the snapshot.
    """
    teams = Team.objects.filter(team_seasons__season_id=season).exclude(logo_path="")
    root = _media_root()
    found: dict[str, str] = {}
    for team in teams.distinct():
        source = (root / team.logo_path).resolve()
        if (
            not source.is_relative_to(root)
            or source.suffix not in CONTENT_TYPES.values()
            or not source.is_file()
            or source.stat().st_size > MAX_LOGO_BYTES
        ):
            continue
        relative = f"{SNAPSHOT_LOGO_DIR}/{team.cfbd_id}{source.suffix}"
        (folder / SNAPSHOT_LOGO_DIR).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / relative)
        found[str(team.cfbd_id)] = relative
    return found


def restore_logos(directory: Path) -> int:
    """Copy the snapshot's logos into ``MEDIA_ROOT`` and return how many.

    Run it after the teams exist. A team that is unknown, an entry that
    escapes the snapshot, an unsupported type or an oversized file is skipped,
    so a bad entry never fails the seed. A later snapshot replaces an earlier
    logo, so seeding oldest season first leaves the newest one.
    """
    manifest = directory.resolve() / MANIFEST_NAME
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return 0
    entries = data.get(MANIFEST_KEY) if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return 0
    base = directory.resolve()
    media = _media_root()
    restored = 0
    for cfbd_id, relative in entries.items():
        source = (base / str(relative)).resolve()
        if (
            not source.is_relative_to(base)
            or source.suffix not in CONTENT_TYPES.values()
            or not source.is_file()
            or source.stat().st_size > MAX_LOGO_BYTES
            or not str(cfbd_id).isdecimal()
        ):
            logger.warning("Skipping snapshot logo entry %r", cfbd_id)
            continue
        team = Team.objects.filter(cfbd_id=int(cfbd_id)).first()
        if team is None:
            continue
        stored = f"{LOGO_DIR}/{team.cfbd_id}{source.suffix}"
        (media / LOGO_DIR).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, media / stored)
        if team.logo_path != stored:
            team.logo_path = stored
            team.save(update_fields=["logo_path"])
        restored += 1
    return restored
