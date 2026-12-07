"""Write a snapshot from the raw response archive (E5-19).

One real sync archives every response it receives. Exporting the newest body
for each request gives a snapshot that ``seed_dev_data --from`` can replay in
any other database with zero CFBD calls.
"""

import json
import logging
import re
import shutil
import tarfile
import tempfile
from collections.abc import Sequence
from pathlib import Path

from django.db.models import Q

from stats.models import RawResponse
from stats.services.raw_archive import params_hash, read_body
from stats.services.snapshot_source import MANIFEST_NAME, SnapshotError

logger = logging.getLogger(__name__)

# Quota snapshots, not data the syncs read.
_SKIPPED_ENDPOINTS = frozenset({"/info"})


def _slug(endpoint: str) -> str:
    """Return a file-name-safe form of an endpoint path."""
    return re.sub(r"[^a-z0-9]+", "_", endpoint.lower()).strip("_") or "root"


def export_snapshot(season: int, output: Path) -> int:
    """Write the archived responses for ``season`` and return how many files.

    ``output`` is a folder, or a path ending in ``.tar.gz``. Requests without a
    season (``/conferences``) are included. Only the newest response per
    request is kept, and the manifest records its endpoint and params.

    Raises:
        SnapshotError: If the archive holds nothing for the season.
    """
    newest: dict[tuple[str, str], RawResponse] = {}
    rows = (
        RawResponse.objects.filter(Q(season=season) | Q(season__isnull=True))
        .select_related("call")
        .order_by("-fetched_at", "-id")
    )
    for row in rows:
        if row.endpoint in _SKIPPED_ENDPOINTS:
            continue
        newest.setdefault((row.endpoint, row.params_hash), row)
    if not newest:
        raise SnapshotError(f"The raw archive holds nothing for {season}")

    as_archive = output.name.endswith(".tar.gz")
    folder = Path(tempfile.mkdtemp(prefix="cfb-export-")) if as_archive else output
    try:
        folder.mkdir(parents=True, exist_ok=True)
        files: dict[str, dict[str, object]] = {}
        for (endpoint, _), row in sorted(newest.items()):
            params = dict(row.call.params)
            if params_hash(params) != row.params_hash:
                logger.warning(
                    "Skipping %s: its params do not match the archive", endpoint
                )
                continue
            name = f"{_slug(endpoint)}_{row.params_hash[:8]}"
            (folder / f"{name}.json").write_text(
                json.dumps(read_body(row)), encoding="utf-8"
            )
            files[name] = {"endpoint": endpoint, "params": params}
        manifest = {"season": season, "files": files}
        (folder / MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        if as_archive:
            output.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(output, "w:gz") as tar:
                for path in sorted(folder.iterdir()):
                    tar.add(path, arcname=path.name)
    finally:
        if as_archive:
            shutil.rmtree(folder, ignore_errors=True)
    return len(files)


def export_snapshots(seasons: Sequence[int], output: Path) -> list[Path]:
    """Write one snapshot per season and return the paths written.

    One season keeps the single-output rules of ``export_snapshot``. Several
    need ``output`` to be a folder; each season becomes ``cfbd-<season>.tar.gz``
    in it, the layout ``seed_dev_data --release`` looks for.

    Raises:
        SnapshotError: If ``output`` ends in ``.tar.gz`` with several seasons, a
            season is repeated, or a season has nothing archived.
    """
    unique = list(dict.fromkeys(seasons))
    if len(unique) != len(seasons):
        raise SnapshotError("A season was given more than once")
    if len(unique) == 1:
        export_snapshot(unique[0], output)
        return [output]
    if output.name.endswith(".tar.gz"):
        raise SnapshotError("Several seasons need --output to be a folder")
    output.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for season in unique:
        target = output / f"cfbd-{season}.tar.gz"
        export_snapshot(season, target)
        written.append(target)
    return written
