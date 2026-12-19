"""A ``ResponseSource`` that answers CFBD requests from recorded files.

A snapshot is a folder holding ``recorded_manifest.json`` and one JSON body per
recorded request. The manifest is the one ``record_cfbd_fixtures`` writes: its
``files`` object maps each file name (without ``.json``) to the ``endpoint`` and
``params`` that produced it. ``export_cfbd_snapshot`` writes the same layout.

Using this source costs zero CFBD calls and writes no ``ApiCallLog`` row.
"""

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import ClassVar, Final, Self, cast

from stats.services.cfbd_types import JSONValue, ParamValue
from stats.services.raw_archive import params_hash

logger = logging.getLogger(__name__)

MANIFEST_NAME: Final = "recorded_manifest.json"


class SnapshotError(Exception):
    """A snapshot is missing, malformed or unsafe to read."""


def normalize_endpoint(endpoint: str) -> str:
    """Return ``endpoint`` with exactly one leading slash.

    The recorder and the syncs spell some paths with a slash and some without.
    """
    return "/" + endpoint.lstrip("/")


def _clean(params: Mapping[str, ParamValue] | None) -> dict[str, ParamValue]:
    """Drop ``None`` params, as the real client does."""
    return {k: v for k, v in (params or {}).items() if v is not None}


class SnapshotSource:
    """Serves recorded bodies by endpoint and params.

    A request the snapshot does not hold answers with an empty list and is
    remembered in ``misses``, so a partial snapshot (say, one week of box
    scores) seeds what it has instead of failing the whole run.
    """

    # Reads files, so a sync need not space its requests out for CFBD's rate limit.
    paces_calls: ClassVar[bool] = False

    def __init__(self, directory: Path) -> None:
        """Index the manifest in ``directory``.

        Raises:
            SnapshotError: If there is no manifest, it is not valid, or a
                listed file escapes ``directory``.
        """
        self.directory = directory.resolve()
        manifest = self.directory / MANIFEST_NAME
        if not manifest.is_file():
            raise SnapshotError(f"No {MANIFEST_NAME} in {directory}")
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SnapshotError(f"Cannot read {manifest}: {error}") from error
        files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, dict) or not files:
            raise SnapshotError(f"{MANIFEST_NAME} lists no files")
        season = data.get("season")
        self.season: int | None = season if isinstance(season, int) else None
        self.misses: list[str] = []
        self._index: dict[tuple[str, str], Path] = {}
        for name, entry in files.items():
            self._index_entry(str(name), entry)

    def _index_entry(self, name: str, entry: object) -> None:
        """Add one manifest entry, rejecting names that leave the folder."""
        if not isinstance(entry, dict) or not isinstance(entry.get("endpoint"), str):
            raise SnapshotError(f"Manifest entry {name!r} has no endpoint")
        path = (self.directory / f"{name}.json").resolve()
        if not path.is_relative_to(self.directory):
            raise SnapshotError(f"Manifest entry {name!r} points outside the snapshot")
        if not path.is_file():
            logger.warning("Snapshot file %s.json is listed but missing", name)
            return
        params = entry.get("params")
        key = (
            normalize_endpoint(entry["endpoint"]),
            params_hash(_clean(cast("dict[str, ParamValue]", params or {}))),
        )
        self._index[key] = path

    def __len__(self) -> int:
        """Return how many requests the snapshot can answer."""
        return len(self._index)

    def get(
        self, endpoint: str, params: Mapping[str, ParamValue] | None = None
    ) -> JSONValue:
        """Return the recorded body, or ``[]`` when the request was not recorded."""
        query = _clean(params)
        path = self._index.get((normalize_endpoint(endpoint), params_hash(query)))
        if path is None:
            self.misses.append(f"{normalize_endpoint(endpoint)} {query}")
            return []
        return cast("JSONValue", json.loads(path.read_text(encoding="utf-8")))

    def __enter__(self) -> Self:
        """Return the source for use in a ``with`` block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Nothing to close."""
