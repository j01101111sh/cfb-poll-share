"""Tests for the optional ``backup`` Compose profile (E12-04).

The script lives inline in ``compose.yaml`` so a self-hoster needs only that
file. These tests read it from there, check the service's wiring, and run the
script on the host with stand-ins for the PostgreSQL tools. The real
``pg_dump`` and ``pg_restore`` are exercised by
``.github/scripts/backup-restore-check.sh``, which CI runs against Docker.
"""

import os
import re
import subprocess  # nosec B404  # runs only `sh` on this repo's own script
from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings

COMPOSE = Path(settings.BASE_DIR) / "compose.yaml"
NAME = re.compile(r"^\d{8}T\d{6}Z$")

# Stand-ins that write what the real tools would read back. ``pg_restore`` and
# ``psql`` record that they ran, so the tests can tell restores from refusals.
FAKE_TOOLS = {
    "pg_dump": 'for arg in "$@"; do case $arg in --file=*) echo dump > "${arg#--file=}";; esac; done',
    "pg_restore": 'echo "pg_restore $*" >> "$FAKE_LOG"',
    "psql": 'echo "psql $*" >> "$FAKE_LOG"',
}


def _compose() -> dict[str, Any]:
    """Return the parsed ``compose.yaml``."""
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def _script() -> str:
    """Return the backup script as the container receives it."""
    # Compose turns ``$$`` into ``$`` when it reads the file.
    return str(_compose()["configs"]["backup-script"]["content"]).replace("$$", "$")


class Sandbox:
    """A temporary ``/backups`` and ``/data`` plus the stand-in tools."""

    def __init__(self, root: Path) -> None:
        """Create the directories and the script, with paths pointed at ``root``."""
        self.root = root
        self.backups = root / "backups"
        self.data = root / "data"
        self.log = root / "tools.log"
        self.backups.mkdir()
        self.data.mkdir()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for tool, body in FAKE_TOOLS.items():
            path = bin_dir / tool
            path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            path.chmod(0o755)
        self.script = root / "backup.sh"
        text = _script().replace("backups=/backups", f"backups={self.backups}")
        # Only the mount point: not "$partial/data.tar.gz" or "$dir/database.dump".
        text = re.sub(r"(?<=[ =])/data(?=[ \n])", str(self.data), text)
        self.script.write_text(text, encoding="utf-8")
        self.env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_LOG": str(self.log),
            "PGDATABASE": "cfb",
        }

    def run(
        self, *args: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the script with ``args`` and return the finished process."""
        return subprocess.run(  # nosec B603 B607  # fixed `sh`, script and arguments
            ["sh", str(self.script), *args],
            env={**self.env, **(env or {})},
            capture_output=True,
            text=True,
            check=False,
        )

    def names(self) -> list[str]:
        """Return the saved backup names, oldest first."""
        return self.run("list").stdout.split()


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    """Return a sandbox with one secret file in ``/data``."""
    box = Sandbox(tmp_path)
    (box.data / "secret_key").write_text("abc\n", encoding="utf-8")
    return box


def test_backup_is_an_opt_in_profile_of_the_postgres_major() -> None:
    """The service only runs with ``--profile backup`` and matches the server."""
    services = _compose()["services"]
    assert services["backup"]["profiles"] == ["backup"]
    assert services["backup"]["image"] == services["postgres"]["image"]


def test_backup_mounts_data_and_a_configurable_backup_location() -> None:
    """It sees the app's ``/data`` and writes to ``BACKUP_PATH`` or a named volume."""
    volumes = _compose()["services"]["backup"]["volumes"]
    assert "app-data:/data" in volumes
    assert "${BACKUP_PATH:-backups}:/backups" in volumes


def test_backup_retention_and_interval_have_defaults() -> None:
    """Seven daily backups are kept unless ``.env`` says otherwise."""
    environment = _compose()["services"]["backup"]["environment"]
    assert environment["BACKUP_KEEP"] == "${BACKUP_KEEP:-7}"
    assert environment["BACKUP_INTERVAL"] == "${BACKUP_INTERVAL:-86400}"


def test_backup_script_is_valid_shell() -> None:
    """``sh -n`` parses the script without running it."""
    result = subprocess.run(  # nosec B603 B607  # fixed `sh -n` on the repo's script
        ["sh", "-n"], input=_script(), capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_once_saves_a_complete_named_backup(sandbox: Sandbox) -> None:
    """A backup holds the dump and the /data archive, and no partial is left."""
    assert sandbox.run("once").returncode == 0
    (name,) = sandbox.names()
    assert NAME.match(name)
    assert {path.name for path in (sandbox.backups / name).iterdir()} == {
        "database.dump",
        "data.tar.gz",
    }
    assert not list(sandbox.backups.glob(".*"))


def test_backup_files_are_private(sandbox: Sandbox) -> None:
    """The archive holds the secret keys, so only its owner may read it."""
    sandbox.run("once")
    (name,) = sandbox.names()
    for path in (sandbox.backups / name).iterdir():
        assert path.stat().st_mode & 0o077 == 0


def test_retention_keeps_only_the_newest(sandbox: Sandbox) -> None:
    """Older backups are removed once more than ``BACKUP_KEEP`` exist."""
    for stamp in ("20240101T000000Z", "20240102T000000Z", "20240103T000000Z"):
        (sandbox.backups / stamp).mkdir()
    assert sandbox.run("once", env={"BACKUP_KEEP": "2"}).returncode == 0
    names = sandbox.names()
    assert len(names) == 2
    assert names[0] == "20240103T000000Z"
    assert names[1] > names[0]


def test_retention_ignores_unrelated_files(sandbox: Sandbox) -> None:
    """Only backup-named directories count or get deleted."""
    (sandbox.backups / "notes.txt").write_text("keep me", encoding="utf-8")
    sandbox.run("once", env={"BACKUP_KEEP": "1"})
    assert (sandbox.backups / "notes.txt").exists()


def test_failed_dump_leaves_no_backup(sandbox: Sandbox) -> None:
    """When ``pg_dump`` fails the run fails and nothing half-written remains."""
    failing = sandbox.root / "bin" / "pg_dump"
    failing.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    assert sandbox.run("once").returncode != 0
    assert list(sandbox.backups.iterdir()) == []


@pytest.mark.parametrize(
    ("variable", "value"),
    [("BACKUP_KEEP", "0"), ("BACKUP_KEEP", "x"), ("BACKUP_INTERVAL", "-5")],
)
def test_invalid_settings_stop_the_script(
    sandbox: Sandbox, variable: str, value: str
) -> None:
    """A mistyped retention or interval is an error, not silent deletion."""
    result = sandbox.run("once", env={variable: value})
    assert result.returncode != 0
    assert variable in result.stderr


def test_restore_replaces_data_and_runs_the_database_restore(sandbox: Sandbox) -> None:
    """Restoring brings back /data as it was and drops the newer files."""
    sandbox.run("once")
    (sandbox.data / "secret_key").write_text("changed\n", encoding="utf-8")
    (sandbox.data / "stale").write_text("x", encoding="utf-8")
    result = sandbox.run("restore")
    assert result.returncode == 0, result.stderr
    assert (sandbox.data / "secret_key").read_text(encoding="utf-8") == "abc\n"
    assert not (sandbox.data / "stale").exists()
    log = sandbox.log.read_text(encoding="utf-8")
    assert "DROP SCHEMA" in log
    assert "pg_restore --no-owner --exit-on-error --single-transaction" in log


@pytest.mark.parametrize("name", ["../etc", "latest/..", "2024", "20240101T000000Z"])
def test_restore_refuses_bad_or_missing_backups(sandbox: Sandbox, name: str) -> None:
    """A path, a malformed name or an unknown backup changes nothing."""
    sandbox.run("once")
    result = sandbox.run("restore", name)
    assert result.returncode != 0
    assert (sandbox.data / "secret_key").exists()
    assert not sandbox.log.exists()


def test_restore_with_no_backups_fails(sandbox: Sandbox) -> None:
    """``restore`` on an empty directory says so instead of wiping /data."""
    result = sandbox.run("restore")
    assert result.returncode != 0
    assert "no backups" in result.stderr
    assert (sandbox.data / "secret_key").exists()


def test_restore_refuses_a_damaged_archive(sandbox: Sandbox) -> None:
    """A corrupt archive is detected before the database or /data are touched."""
    sandbox.run("once")
    (name,) = sandbox.names()
    (sandbox.backups / name / "data.tar.gz").write_bytes(b"not a tarball")
    result = sandbox.run("restore", name)
    assert result.returncode != 0
    assert "damaged" in result.stderr
    assert (sandbox.data / "secret_key").exists()
    # The stand-in ``pg_restore --list`` logs, but nothing was dropped or loaded.
    assert "DROP SCHEMA" not in sandbox.log.read_text(encoding="utf-8")


def test_unknown_command_is_an_error(sandbox: Sandbox) -> None:
    """Anything but loop, once, list and restore exits non-zero."""
    assert sandbox.run("frobnicate").returncode != 0
