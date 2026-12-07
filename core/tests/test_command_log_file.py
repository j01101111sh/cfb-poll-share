"""Tests for per-run command log files."""

import logging
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError, OutputWrapper
from django.test import override_settings

from core.log.command_file import command_log_file, prune_logs
from core.log.redaction import register_secret

logger = logging.getLogger("core.tests.command_log")


def test_nothing_written_when_unset() -> None:
    """With ``COMMAND_LOG_DIR`` unset (prod, tests) no file handler is added."""
    before = list(logging.getLogger().handlers)
    with command_log_file("demo", OutputWrapper(StringIO())) as path:
        assert path is None
        assert logging.getLogger().handlers == before


def test_records_are_written_and_handler_removed(tmp_path: Path) -> None:
    """Log records inside the block reach the file; the handler is then removed."""
    before = list(logging.getLogger().handlers)
    out = StringIO()
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path / "logs"),
        command_log_file("demo", OutputWrapper(out)) as path,
    ):
        assert path is not None
        logger.warning("hello from the run")
    assert logging.getLogger().handlers == before
    assert path is not None
    assert "hello from the run" in path.read_text()
    assert str(path) in out.getvalue()
    assert path.name.startswith("demo-")


def test_secrets_are_redacted_in_the_file(tmp_path: Path) -> None:
    """The file handler masks secrets like the console handler does."""
    register_secret("s3cr3t-value-123")
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        command_log_file("demo", OutputWrapper(StringIO())) as path,
    ):
        logger.warning("key is s3cr3t-value-123 and token=abc123")
    assert path is not None
    text = path.read_text()
    assert "s3cr3t-value-123" not in text
    assert "abc123" not in text
    assert "[REDACTED]" in text


def test_prune_keeps_newest(tmp_path: Path) -> None:
    """Only the newest N files of the named command are kept."""
    for day in range(1, 6):
        (tmp_path / f"demo-2026010{day}T000000000000Z.log").write_text("x")
    other = tmp_path / "other-20260101T000000000000Z.log"
    other.write_text("x")
    prune_logs(tmp_path, "demo", keep=2)
    assert sorted(p.name for p in tmp_path.glob("demo-*")) == [
        "demo-20260104T000000000000Z.log",
        "demo-20260105T000000000000Z.log",
    ]
    assert other.exists()


def test_unwritable_directory_does_not_fail(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A log directory that cannot be created logs a warning and yields None."""
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    with (
        override_settings(COMMAND_LOG_DIR=blocker / "logs"),
        command_log_file("demo", OutputWrapper(StringIO())) as path,
    ):
        assert path is None
    assert "Cannot write command log" in caplog.text


@pytest.mark.django_db
def test_export_command_writes_a_log_file(tmp_path: Path) -> None:
    """A real command (failing on an empty archive) still creates its log file."""
    logs = tmp_path / "logs"
    with (
        override_settings(COMMAND_LOG_DIR=logs),
        pytest.raises(CommandError, match="holds nothing"),
    ):
        call_command("export_cfbd_snapshot", season=[2099], output=tmp_path / "o")
    assert list(logs.glob("export_cfbd_snapshot-*.log"))


def test_dev_settings_enable_the_log_dir() -> None:
    """Dev settings point ``COMMAND_LOG_DIR`` at ``DATA_DIR/logs``; base leaves it unset."""
    from config.settings import base, dev

    assert base.COMMAND_LOG_DIR is None
    assert dev.COMMAND_LOG_DIR == base.DATA_DIR / "logs"
