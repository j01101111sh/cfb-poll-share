"""Tests for the entrypoint's per-start log file."""

import logging
import secrets
import sys
from pathlib import Path

import pytest
from django.test import override_settings

from core.log.redaction import register_secret
from core.log.startup_file import startup_log_file

logger = logging.getLogger("core.tests.startup_log")


def test_nothing_changes_when_unset(capsys: pytest.CaptureFixture[str]) -> None:
    """With ``COMMAND_LOG_DIR`` unset (prod, tests) output is left alone."""
    handlers = list(logging.getLogger().handlers)
    stdout = sys.stdout
    with startup_log_file("web") as path:
        assert path is None
        assert sys.stdout is stdout
        assert logging.getLogger().handlers == handlers
    assert capsys.readouterr().out == ""


def test_records_and_stdout_reach_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Log records, ``django`` records and printed lines are all in the file."""
    stdout = sys.stdout
    handlers = list(logging.getLogger().handlers)
    django_handlers = list(logging.getLogger("django").handlers)
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path / "logs"),
        startup_log_file("worker") as path,
    ):
        logger.warning("from the project")
        logging.getLogger("django.db").warning("from django")
        sys.stdout.write("  Applying demo.0001_initial...")
        sys.stdout.flush()
        sys.stdout.write("\x1b[32m OK\x1b[0m\n")
        sys.stdout.write("no newline")
    assert sys.stdout is stdout
    assert logging.getLogger().handlers == handlers
    assert logging.getLogger("django").handlers == django_handlers
    assert path is not None
    assert path.name.startswith("startup-worker-")
    text = path.read_text()
    assert "from the project" in text
    assert "from django" in text
    assert "  Applying demo.0001_initial... OK\n" in text
    assert "no newline" in text
    out = capsys.readouterr().out
    assert f"Logging to {path}" in out
    assert "Applying demo.0001_initial..." in out


def test_runserver_writes_the_web_file(tmp_path: Path) -> None:
    """The dev stack's ``runserver`` role is its web role."""
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        startup_log_file("runserver") as path,
    ):
        pass
    assert path is not None
    assert path.name.startswith("startup-web-")


def test_secrets_and_setup_tokens_are_redacted(tmp_path: Path) -> None:
    """A registered secret and a setup link are masked, in logs and on stdout."""
    # Fixed stand-ins: CodeQL reads variables named like credentials as real
    # ones and reports this deliberate logging as a clear-text leak.
    planted = "planted-value-1234567890"
    link_part = "setup-link-part-0987654321"
    register_secret(planted)
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        startup_log_file("web") as path,
    ):
        logger.warning("logged %s at /setup/%s/", planted, link_part)
        sys.stdout.write(f"printed {planted[:5]}")
        sys.stdout.write(f"{planted[5:]} setup_token={link_part}\n")
    assert path is not None
    text = path.read_text()
    assert planted not in text
    assert link_part not in text
    assert text.count("[REDACTED]") == 4


def test_sql_logging_is_left_out(tmp_path: Path) -> None:
    """SQL parameters can hold the setup token, so SQL records never reach the file."""
    token = secrets.token_urlsafe(32)
    sql_logger = logging.getLogger("django.db.backends")
    level = sql_logger.level
    sql_logger.setLevel(logging.DEBUG)
    try:
        with (
            override_settings(COMMAND_LOG_DIR=tmp_path),
            startup_log_file("web") as path,
        ):
            sql_logger.debug("INSERT INTO t VALUES (%s); args=%s", token, (token,))
    finally:
        sql_logger.setLevel(level)
    assert path is not None
    assert token not in path.read_text()


def test_stderr_is_not_copied(tmp_path: Path) -> None:
    """The setup token banner goes to stderr, which stays out of the file."""
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        startup_log_file("web") as path,
    ):
        sys.stderr.write("the token banner\n")
    assert path is not None
    assert "the token banner" not in path.read_text()


def test_a_failed_start_leaves_its_traceback(tmp_path: Path) -> None:
    """An error leaving the block is written to the file and still raised."""

    def fail() -> None:
        """Print half a line, then break as a startup hook would."""
        with startup_log_file("web"):
            sys.stdout.write("  Applying demo.0002_broken...")
            raise RuntimeError("hook broke")

    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        pytest.raises(RuntimeError, match="hook broke"),
    ):
        fail()
    text = next(tmp_path.glob("startup-web-*.log")).read_text()
    assert text.index("demo.0002_broken") < text.index("Startup failed")
    assert "RuntimeError: hook broke" in text


def test_newest_twenty_files_per_role_are_kept(tmp_path: Path) -> None:
    """Old startup files of the same role are pruned; other roles keep theirs."""
    for number in range(25):
        (tmp_path / f"startup-web-20200101T0000{number:02d}000000Z.log").write_text("x")
    other = tmp_path / "startup-worker-20200101T000000000000Z.log"
    other.write_text("x")
    with (
        override_settings(COMMAND_LOG_DIR=tmp_path),
        startup_log_file("web") as path,
    ):
        pass
    files = sorted(tmp_path.glob("startup-web-*.log"))
    assert len(files) == 20
    assert files[-1] == path
    assert other.exists()


def test_unwritable_directory_warns_and_carries_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A directory that cannot be made gives a warning, not an error."""
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    ran = False
    with (
        override_settings(COMMAND_LOG_DIR=blocker / "logs"),
        startup_log_file("web") as path,
    ):
        ran = True
    assert ran
    assert path is None
    assert "Cannot write startup log" in caplog.text
