"""Tests for scripts/once.sh, which lets ``cfbup`` skip processes already running."""

import shutil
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
    shutil.copy(shutil.which("sleep") or "/bin/sleep", fake)
    running = subprocess.Popen([str(fake), "60"])  # nosec B603  # temp copy of sleep
    # Reap the process as soon as it exits: a zombie still answers ``kill -0``.
    reaper = threading.Thread(target=running.wait, daemon=True)
    reaper.start()
    script = subprocess.Popen(  # nosec B603  # fixed script, no user input
        [str(SCRIPT), r"^\S*fake-role 60$", "echo", "started"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert script.stdout is not None
        first_line = script.stdout.readline()
        running.terminate()
        reaper.join(timeout=30)
        output = first_line + script.stdout.read()
        assert script.wait(timeout=30) == 1
    finally:
        running.kill()
        script.kill()
    assert "already running" in first_line
    assert "started" not in output.replace("already running", "")
