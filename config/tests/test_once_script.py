"""Tests for scripts/once.sh, which lets ``cfbup`` skip processes already running."""

import contextlib
import os
import shutil
import signal
import subprocess  # nosec B404  # runs only this repo's own script
import sys
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "once.sh"
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("pgrep") is None,
    reason="needs Linux and pgrep",
)


def test_starts_the_command_when_nothing_matches() -> None:
    """With no matching process the command runs in its place."""
    result = subprocess.run(  # nosec B603  # fixed script, no user input
        [str(SCRIPT), "^nothing-has-this-command-line$", "echo", "started"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "started"


def test_reports_a_running_process_instead_of_starting_another(
    tmp_path: Path,
) -> None:
    """A matching process is reported, not duplicated, and its exit ends the wait."""
    fake = tmp_path / "fake-role"
    # A shell script, not a copy of ``sleep``: a multi-call coreutils (as on newer
    # Ubuntu) refuses to run under another name. Its command line is
    # "/bin/sh <path>/fake-role 60" for as long as it runs.
    fake.write_text("#!/bin/sh\nsleep 60\n")
    fake.chmod(0o755)
    running = subprocess.Popen(  # nosec B603  # temp script that only sleeps
        [str(fake), "60"], start_new_session=True
    )
    # Reap the process as soon as it exits: a zombie still answers ``kill -0``.
    reaper = threading.Thread(target=running.wait, daemon=True)
    reaper.start()
    script = subprocess.Popen(  # nosec B603  # fixed script, no user input
        [str(SCRIPT), r"fake-role 60$", "echo", "started"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert script.stdout is not None
        first_line = script.stdout.readline()
        os.killpg(running.pid, signal.SIGTERM)  # the script and its sleep
        reaper.join(timeout=30)
        output = first_line + script.stdout.read()
        assert script.wait(timeout=30) == 1
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(running.pid, signal.SIGKILL)
        script.kill()
    assert "already running" in first_line
    assert "started" not in output.replace("already running", "")
