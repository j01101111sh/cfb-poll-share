"""Tests for resolving built frontend assets from the Vite manifest."""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings

from core.services.frontend_manifest import (
    EntryAssets,
    FrontendManifestError,
    Manifest,
    asset_url,
    entry_assets,
    load_manifest,
)

# A manifest shaped like Vite's output, with shared chunks, an import cycle,
# a dynamic import and CSS at several levels.
FIXTURE = Path(__file__).parent / "fixtures" / "frontend_manifest.json"


@pytest.fixture
def manifest_file(tmp_path: Path) -> Iterator[Path]:
    """Copy the recorded manifest to a temporary file and point settings at it."""
    path = tmp_path / "manifest.json"
    path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    with override_settings(FRONTEND_MANIFEST_PATH=path):
        yield path


def test_load_manifest_reads_configured_path(manifest_file: Path) -> None:
    """The manifest is read from ``FRONTEND_MANIFEST_PATH`` by default."""
    manifest = load_manifest()
    assert manifest["frontend/src/main.ts"]["file"] == "assets/main-D26Jiqou.js"


def test_load_manifest_missing_file_names_the_fix(tmp_path: Path) -> None:
    """A missing manifest raises an error that tells the developer to build."""
    with pytest.raises(FrontendManifestError, match="npm run build"):
        load_manifest(tmp_path / "absent.json")


def test_load_manifest_rejects_invalid_json(tmp_path: Path) -> None:
    """A truncated manifest raises a manifest error, not a raw JSON error."""
    path = tmp_path / "manifest.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(FrontendManifestError, match="could not be read"):
        load_manifest(path)


@pytest.mark.parametrize(
    "content",
    [[], {"a.ts": "assets/a.js"}, {"a.ts": {"name": "a"}}, {"a.ts": {"file": 1}}],
)
def test_load_manifest_rejects_wrong_shape(tmp_path: Path, content: object) -> None:
    """JSON that is not a map of chunks with a ``file`` string is rejected."""
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(FrontendManifestError, match="not a Vite manifest"):
        load_manifest(path)


def test_load_manifest_rereads_after_rebuild(manifest_file: Path) -> None:
    """A rebuilt manifest is picked up without restarting the process."""
    assert "frontend/src/main.ts" in load_manifest()

    manifest_file.write_text(
        json.dumps({"frontend/src/other.ts": {"file": "assets/other-1.js"}}),
        encoding="utf-8",
    )
    # Force a distinct mtime; some filesystems have coarse timestamps.
    stat = manifest_file.stat()
    os.utime(manifest_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert list(load_manifest()) == ["frontend/src/other.ts"]


def test_load_manifest_is_cached_while_unchanged(manifest_file: Path) -> None:
    """An unchanged manifest is parsed once and then served from the cache."""
    assert load_manifest() is load_manifest()


def test_asset_url_returns_hashed_static_url(manifest_file: Path) -> None:
    """A non-entry asset resolves to its hashed file under ``STATIC_URL``."""
    assert (
        asset_url("frontend/src/img/logo.svg")
        == "/static/dist/assets/logo-H1i2J3k4.svg"
    )


def test_asset_url_unknown_entry_names_the_fix(manifest_file: Path) -> None:
    """An unknown name raises an error that points at ``vite.config.ts``."""
    with pytest.raises(FrontendManifestError, match=r"vite\.config\.ts"):
        asset_url("frontend/src/missing.ts")


def test_entry_assets_for_script_entry(manifest_file: Path) -> None:
    """A script entry yields itself, its static imports and all their CSS."""
    assert entry_assets("frontend/src/main.ts") == EntryAssets(
        scripts=("/static/dist/assets/main-D26Jiqou.js",),
        preloads=(
            "/static/dist/assets/shared-Bx1yQ2aZ.js",
            "/static/dist/assets/util-Q7r8S9tU.js",
        ),
        stylesheets=(
            "/static/dist/assets/main-Cq9aA1bB.css",
            "/static/dist/assets/shared-Kk2LmN3o.css",
        ),
    )


def test_entry_assets_skips_dynamic_imports(manifest_file: Path) -> None:
    """Dynamically imported chunks and their CSS load on demand, not up front."""
    assets = entry_assets("frontend/src/main.ts")
    every_url = (*assets.scripts, *assets.preloads, *assets.stylesheets)
    assert not any("chart-" in url for url in every_url)


def test_entry_assets_for_stylesheet_entry(manifest_file: Path) -> None:
    """A CSS entry yields only a stylesheet."""
    assert entry_assets("frontend/src/styles/main.css") == EntryAssets(
        scripts=(),
        preloads=(),
        stylesheets=("/static/dist/assets/main-BoNrWLly.css",),
    )


def test_entry_assets_uses_explicit_manifest() -> None:
    """A manifest passed in is used instead of reading the configured file."""
    manifest: Manifest = {"frontend/src/a.ts": {"file": "assets/a-1.js"}}
    assets = entry_assets("frontend/src/a.ts", manifest=manifest)
    assert assets.scripts == ("/static/dist/assets/a-1.js",)


def test_entry_assets_missing_import_raises(manifest_file: Path) -> None:
    """A manifest that references a chunk it does not contain is reported."""
    manifest: Manifest = {
        "frontend/src/a.ts": {"file": "assets/a.js", "imports": ["_gone.js"]}
    }
    with pytest.raises(FrontendManifestError, match=r"_gone\.js"):
        entry_assets("frontend/src/a.ts", manifest=manifest)


def test_default_manifest_path_is_under_static_dist() -> None:
    """By default the manifest is read from ``static/dist/`` in the project."""
    assert settings.FRONTEND_MANIFEST_PATH == (
        settings.BASE_DIR / "static" / "dist" / "manifest.json"
    )
