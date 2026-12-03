"""Tests for first-run secret key generation and persistence (E3-02)."""

import base64
import logging
import threading
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from config import secret_keys
from config.secret_keys import (
    ensure_secret_keys,
    generate_field_encryption_key,
    generate_secret_key,
    load_persisted_keys,
    read_key_file,
    write_key_file,
)
from core.log.filters import SecretRedactionFilter
from core.log.redaction import REDACTED

KEY_NAMES: tuple[str, ...] = ("SECRET_KEY", "FIELD_ENCRYPTION_KEY")


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """Return a data directory that does not exist yet."""
    return tmp_path / "data"


@pytest.fixture
def environ(data_dir: Path) -> dict[str, str]:
    """Return an environment that points DATA_DIR at ``data_dir`` and sets no keys."""
    return {"DATA_DIR": str(data_dir)}


def _mode(path: Path) -> int:
    """Return the permission bits of ``path``."""
    return path.stat().st_mode & 0o777


def test_secret_key_is_urlsafe_and_long() -> None:
    """A generated SECRET_KEY is ``token_urlsafe(50)``: 67 URL-safe characters."""
    key = generate_secret_key()
    assert len(key) == 67
    assert key.replace("-", "").replace("_", "").isalnum()
    assert generate_secret_key() != key


def test_field_encryption_key_is_32_bytes_of_urlsafe_base64() -> None:
    """A generated field encryption key decodes to 32 bytes, as Fernet expects."""
    key = generate_field_encryption_key()
    assert len(base64.urlsafe_b64decode(key)) == 32
    assert generate_field_encryption_key() != key


def test_first_run_generates_both_keys_with_mode_0600(
    environ: dict[str, str], data_dir: Path
) -> None:
    """With no keys set, both are generated, saved 0600 and exported."""
    ensure_secret_keys(environ)
    for name, file_name in (
        ("SECRET_KEY", "secret_key"),
        ("FIELD_ENCRYPTION_KEY", "field_encryption_key"),
    ):
        path = data_dir / file_name
        assert _mode(path) == 0o600
        assert path.read_text(encoding="ascii") == f"{environ[name]}\n"
    assert _mode(data_dir) == 0o700
    # No temporary files are left behind.
    assert sorted(p.name for p in data_dir.iterdir()) == [
        "field_encryption_key",
        "secret_key",
    ]


def test_keys_survive_a_restart(environ: dict[str, str]) -> None:
    """A second start (a fresh environment, same volume) gets the same keys."""
    ensure_secret_keys(environ)
    first = {name: environ[name] for name in KEY_NAMES}
    restarted = {"DATA_DIR": environ["DATA_DIR"]}
    ensure_secret_keys(restarted)
    assert {name: restarted[name] for name in KEY_NAMES} == first


def test_environment_key_wins_and_is_not_saved(
    environ: dict[str, str], data_dir: Path
) -> None:
    """A SECRET_KEY from the environment is kept and never written to disk."""
    environ["SECRET_KEY"] = "from-the-environment"  # nosec B105  # test value
    ensure_secret_keys(environ)
    assert environ["SECRET_KEY"] == "from-the-environment"  # nosec B105  # test value
    assert not (data_dir / "secret_key").exists()
    # The other key is still generated.
    assert (data_dir / "field_encryption_key").is_file()


def test_environment_key_wins_over_an_existing_file(
    environ: dict[str, str], data_dir: Path
) -> None:
    """Setting the variable later overrides the saved key without touching it."""
    ensure_secret_keys(environ)
    saved = (data_dir / "secret_key").read_text(encoding="ascii")
    restarted = {
        "DATA_DIR": environ["DATA_DIR"],
        "SECRET_KEY": "rotated-by-the-host",  # nosec B105  # test value
    }
    ensure_secret_keys(restarted)
    assert restarted["SECRET_KEY"] == "rotated-by-the-host"  # nosec B105  # test value
    assert (data_dir / "secret_key").read_text(encoding="ascii") == saved


def test_blank_environment_value_counts_as_unset(environ: dict[str, str]) -> None:
    """An empty or whitespace-only variable is replaced by a generated key."""
    environ["SECRET_KEY"] = "   "  # nosec B105  # blank means unset
    ensure_secret_keys(environ)
    assert len(environ["SECRET_KEY"]) == 67


def test_keys_are_never_logged(
    environ: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    """Generation logs where the keys went, never the keys themselves."""
    with caplog.at_level(logging.DEBUG, logger="config.secret_keys"):
        ensure_secret_keys(environ)
        ensure_secret_keys(environ)
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "Generated SECRET_KEY" in text
    assert "Generated FIELD_ENCRYPTION_KEY" in text
    for name in KEY_NAMES:
        assert environ[name] not in text


def test_existing_loose_file_is_narrowed_to_0600(
    data_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A key file others can read is set to 0600, with a warning."""
    data_dir.mkdir()
    path = data_dir / "secret_key"
    path.write_text("restored-from-backup\n", encoding="ascii")
    path.chmod(0o644)
    assert read_key_file(path) == "restored-from-backup"
    assert _mode(path) == 0o600
    assert "readable by other users" in caplog.text
    assert "restored-from-backup" not in caplog.text


def test_empty_key_file_stops_startup(data_dir: Path) -> None:
    """An empty key file is an error, never silently replaced."""
    data_dir.mkdir()
    (data_dir / "field_encryption_key").write_text("\n", encoding="ascii")
    with pytest.raises(ImproperlyConfigured, match="is empty"):
        ensure_secret_keys({"DATA_DIR": str(data_dir)})


def test_unwritable_data_dir_names_the_fix(
    environ: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """When DATA_DIR cannot be written, the error says to mount a volume or set the key."""

    def deny(*args: object) -> int:
        """Fail as ``os.open`` does on a read-only or root-owned volume."""
        raise PermissionError(13, "Permission denied")

    # Patched rather than chmod-ed, because root ignores file modes.
    monkeypatch.setattr(secret_keys.os, "open", deny)
    with pytest.raises(
        ImproperlyConfigured, match=r"Permission denied\. Mount a writable volume"
    ):
        ensure_secret_keys(environ)


def test_write_keeps_the_first_key_when_one_already_exists(data_dir: Path) -> None:
    """A container that loses the race returns the key the winner saved."""
    data_dir.mkdir()
    path = data_dir / "secret_key"
    assert write_key_file(path, "winner") == "winner"
    assert write_key_file(path, "loser") == "winner"
    assert path.read_text(encoding="ascii") == "winner\n"
    assert [p.name for p in data_dir.iterdir()] == ["secret_key"]


def test_simultaneous_starts_agree_on_one_key(data_dir: Path) -> None:
    """Containers starting together on one volume all end up with the same keys."""
    environments = [{"DATA_DIR": str(data_dir)} for _ in range(8)]
    barrier = threading.Barrier(len(environments))

    def start(environment: dict[str, str]) -> None:
        """Wait for every other start, then run the hook."""
        barrier.wait()
        ensure_secret_keys(environment)

    threads = [threading.Thread(target=start, args=(e,)) for e in environments]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for name in KEY_NAMES:
        assert len({environment[name] for environment in environments}) == 1


def test_settings_loader_reads_but_never_generates(data_dir: Path) -> None:
    """``load_persisted_keys`` exports saved keys and creates nothing."""
    environ: dict[str, str] = {}
    load_persisted_keys(data_dir, environ)
    assert environ == {}
    assert not data_dir.exists()

    ensure_secret_keys(saved := {"DATA_DIR": str(data_dir)})
    load_persisted_keys(data_dir, environ)
    assert environ == {name: saved[name] for name in KEY_NAMES}


def test_settings_loader_lets_the_environment_win(data_dir: Path) -> None:
    """A set variable is left alone by the settings loader too."""
    ensure_secret_keys({"DATA_DIR": str(data_dir)})
    environ = {"SECRET_KEY": "from-the-environment"}  # nosec B105  # test value
    load_persisted_keys(data_dir, environ)
    assert environ["SECRET_KEY"] == "from-the-environment"  # nosec B105  # test value
    assert "FIELD_ENCRYPTION_KEY" in environ


def test_default_data_dir_is_the_volume_mount() -> None:
    """Without DATA_DIR, keys go to /data, where the image creates the mount point."""
    assert secret_keys.data_dir({}) == Path("/data")


def test_keys_loaded_from_files_are_redacted_from_logs(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keys read from DATA_DIR are masked like keys set in the environment."""
    for name in KEY_NAMES:
        # Empty counts as unset, and monkeypatch removes the exported key after.
        monkeypatch.setenv(name, "")
    ensure_secret_keys(saved := {"DATA_DIR": str(data_dir)})
    # The settings loader exports into os.environ, which the filter reads.
    load_persisted_keys(data_dir)
    log_filter = SecretRedactionFilter()
    for name in KEY_NAMES:
        record = logging.LogRecord(
            "test", logging.INFO, __file__, 1, "key is %s", (saved[name],), None
        )
        log_filter.filter(record)
        assert record.getMessage() == f"key is {REDACTED}"
