"""Ship team logos as one separate snapshot asset (#684).

Logos are image files under ``MEDIA_ROOT``, not CFBD responses, and a team's
logo is the same in every season. So they live in their own archive,
``cfbd-logos.tar.gz``, beside the per-season snapshots: a ``logos/`` folder with
one file per team, and ``logos_manifest.json`` mapping CFBD team id to path.
Seeding copies the files back and sets ``Team.logo_path``, so a seeded database
shows logos with no network call. A release without the asset seeds as before.
"""

import json
import logging
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Final

from django.conf import settings

from stats.models import Team
from stats.services.snapshot_source import SnapshotError
from stats.services.team_logos import CONTENT_TYPES, LOGO_DIR, MAX_LOGO_BYTES

logger = logging.getLogger(__name__)

LOGOS_MANIFEST_NAME: Final = "logos_manifest.json"
SNAPSHOT_LOGO_DIR: Final = "logos"


def _media_root() -> Path:
    """Return the resolved media directory."""
    return Path(settings.MEDIA_ROOT).resolve()


def _usable(path: Path, root: Path) -> bool:
    """Return whether ``path`` is a small raster image inside ``root``."""
    return (
        path.is_relative_to(root)
        and path.suffix in CONTENT_TYPES.values()
        and path.is_file()
        and path.stat().st_size <= MAX_LOGO_BYTES
    )


def _collect(folder: Path) -> dict[str, str]:
    """Copy every stored team logo into ``folder`` and return the id-to-path map."""
    root = _media_root()
    found: dict[str, str] = {}
    for team in Team.objects.exclude(logo_path="").order_by("cfbd_id"):
        source = (root / team.logo_path).resolve()
        if not _usable(source, root):
            continue
        relative = f"{SNAPSHOT_LOGO_DIR}/{team.cfbd_id}{source.suffix}"
        (folder / SNAPSHOT_LOGO_DIR).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / relative)
        found[str(team.cfbd_id)] = relative
    return found


def export_logos(output: Path) -> int:
    """Write every stored team logo to ``output`` and return how many.

    ``output`` is a folder, or a path ending in ``.tar.gz``.

    Raises:
        SnapshotError: If no team has a downloaded logo.
    """
    as_archive = output.name.endswith(".tar.gz")
    folder = Path(tempfile.mkdtemp(prefix="cfb-logos-")) if as_archive else output
    try:
        folder.mkdir(parents=True, exist_ok=True)
        found = _collect(folder)
        if not found:
            raise SnapshotError("No team has a downloaded logo to export")
        (folder / LOGOS_MANIFEST_NAME).write_text(
            json.dumps({"logos": found}, indent=2, sort_keys=True), encoding="utf-8"
        )
        if as_archive:
            output.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(output, "w:gz") as tar:
                for path in sorted(folder.iterdir()):
                    tar.add(path, arcname=path.name)
    finally:
        if as_archive:
            shutil.rmtree(folder, ignore_errors=True)
    return len(found)


def restore_logos(directory: Path) -> int:
    """Copy the logos in ``directory`` into ``MEDIA_ROOT`` and return how many.

    Run it after the teams exist. A team that is unknown, an entry that
    escapes the folder, an unsupported type or an oversized file is skipped, so
    a bad entry never fails the seed.

    Raises:
        SnapshotError: If the logos manifest is missing or not valid.
    """
    base = directory.resolve()
    try:
        data = json.loads((base / LOGOS_MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SnapshotError(f"Cannot read {LOGOS_MANIFEST_NAME}: {error}") from error
    entries = data.get("logos") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise SnapshotError(f"{LOGOS_MANIFEST_NAME} lists no logos")
    media = _media_root()
    restored = 0
    for cfbd_id, relative in entries.items():
        source = (base / str(relative)).resolve()
        if not str(cfbd_id).isdecimal() or not _usable(source, base):
            logger.warning("Skipping logo entry %r", cfbd_id)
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
