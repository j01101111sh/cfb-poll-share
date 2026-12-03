"""Resolve built frontend assets from the bundler's manifest.

``npm run build`` writes hashed files and a ``manifest.json`` into
``static/dist/``. This module reads that manifest so templates can link the
right files without Node at runtime. See
``docs/adr/0001-frontend-build-with-vite.md``.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from django.conf import settings
from django.templatetags.static import static

logger = logging.getLogger(__name__)

# Built files live under this prefix inside the static files tree.
DIST_PREFIX = "dist/"


class ManifestChunk(TypedDict):
    """One entry of the manifest, as Vite writes it."""

    file: str
    src: NotRequired[str]
    name: NotRequired[str]
    isEntry: NotRequired[bool]
    imports: NotRequired[list[str]]
    dynamicImports: NotRequired[list[str]]
    css: NotRequired[list[str]]
    assets: NotRequired[list[str]]


type Manifest = Mapping[str, ManifestChunk]


class FrontendManifestError(Exception):
    """Raised when the manifest is missing, unreadable or lacks an entry."""


@dataclass(frozen=True, slots=True)
class EntryAssets:
    """Static URLs a page needs to load one entry point.

    Attributes:
        scripts: Module scripts to load, the entry itself first.
        preloads: Imported chunks to fetch early with ``modulepreload``.
        stylesheets: Stylesheets, from the entry and every chunk it imports.
    """

    scripts: tuple[str, ...]
    preloads: tuple[str, ...]
    stylesheets: tuple[str, ...]


def manifest_path() -> Path:
    """Return the configured path of the manifest file."""
    return Path(settings.FRONTEND_MANIFEST_PATH)


def load_manifest(path: Path | None = None) -> Manifest:
    """Return the parsed manifest, re-reading it only when the file changes.

    Args:
        path: Manifest to read. Defaults to ``settings.FRONTEND_MANIFEST_PATH``.

    Raises:
        FrontendManifestError: If the file is missing or is not valid JSON.
    """
    resolved = path if path is not None else manifest_path()
    try:
        mtime_ns = resolved.stat().st_mtime_ns
    except FileNotFoundError as exc:
        msg = f"Frontend manifest not found at {resolved}. Run `npm run build`."
        raise FrontendManifestError(msg) from exc
    # Keying the cache on mtime lets `npm run dev` rebuilds show up without a
    # restart, while production reads the file once per process.
    return _read_manifest(resolved, mtime_ns)


@lru_cache(maxsize=4)
def _read_manifest(path: Path, mtime_ns: int) -> Manifest:
    """Read and validate the manifest at ``path``; ``mtime_ns`` keys the cache."""
    logger.debug("Loading frontend manifest %s (mtime %d)", path, mtime_ns)
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"Frontend manifest at {path} could not be read: {exc}"
        raise FrontendManifestError(msg) from exc
    if not isinstance(data, dict) or not all(
        isinstance(chunk, dict) and isinstance(chunk.get("file"), str)
        for chunk in data.values()
    ):
        msg = f"Frontend manifest at {path} is not a Vite manifest."
        raise FrontendManifestError(msg)
    return cast("Manifest", data)


def _chunk(manifest: Manifest, name: str) -> ManifestChunk:
    """Return the manifest entry called ``name``, or raise a helpful error."""
    try:
        return manifest[name]
    except KeyError:
        msg = (
            f"{name!r} is not in the frontend manifest. Add it to the entries in "
            "vite.config.ts and run `npm run build`."
        )
        raise FrontendManifestError(msg) from None


def asset_url(name: str, manifest: Manifest | None = None) -> str:
    """Return the static URL of the built file for manifest entry ``name``.

    Args:
        name: A manifest key, such as ``"frontend/src/main.ts"``.
        manifest: Manifest to use. Defaults to :func:`load_manifest`.
    """
    resolved = manifest if manifest is not None else load_manifest()
    return static(DIST_PREFIX + _chunk(resolved, name)["file"])


def entry_assets(name: str, manifest: Manifest | None = None) -> EntryAssets:
    """Return every URL needed to load entry ``name``.

    Walks the entry's static imports (not dynamic ones, which load on demand)
    so their scripts can be preloaded and their CSS linked up front.

    Args:
        name: A manifest key, such as ``"frontend/src/main.ts"``.
        manifest: Manifest to use. Defaults to :func:`load_manifest`.
    """
    resolved = manifest if manifest is not None else load_manifest()
    entry = _chunk(resolved, name)

    preloads: list[str] = []
    stylesheets: list[str] = []
    seen: set[str] = set()
    pending: list[str] = [name]
    while pending:
        key = pending.pop(0)
        if key in seen:
            continue
        seen.add(key)
        chunk = _chunk(resolved, key)
        if key != name:
            preloads.append(chunk["file"])
        stylesheets.extend(chunk.get("css", []))
        pending.extend(chunk.get("imports", []))

    def urls(files: list[str]) -> tuple[str, ...]:
        """Map built file names to static URLs, dropping duplicates in order."""
        return tuple(static(DIST_PREFIX + file) for file in dict.fromkeys(files))

    entry_file = entry["file"]
    if entry_file.endswith(".css"):
        return EntryAssets(
            scripts=(), preloads=(), stylesheets=urls([entry_file, *stylesheets])
        )
    return EntryAssets(
        scripts=urls([entry_file]),
        preloads=urls(preloads),
        stylesheets=urls(stylesheets),
    )
