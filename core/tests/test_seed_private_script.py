"""Tests for scripts/seed_private.sh using stubbed gh, uv and psql."""

import os
import stat
import subprocess  # nosec B404  # runs only this repo's own script
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_private.sh"


def _stub(path: Path, body: str) -> None:
    """Write an executable shell stub."""
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def stub_bin(tmp_path: Path) -> Path:
    """Return a bin folder whose uv, gh and psql stubs log their calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    _stub(
        bin_dir / "uv",
        f'echo "uv $*" >> "{log}"; echo "tok=$DEV_SEED_TOKEN" >> "{log}"',
    )
    _stub(bin_dir / "gh", 'echo "ghtoken123"')
    _stub(bin_dir / "psql", f'echo "psql" >> "{log}"')
    return bin_dir


def _run(
    stub_bin: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the script with the stub folder first on PATH and a clean env."""
    full_env = {
        "PATH": f"{stub_bin}:{os.environ['PATH']}",
        "SEED_ASSUME_YES": "1",
        **(env or {}),
    }
    return subprocess.run(  # nosec B603  # fixed repo script, stubbed tools
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=full_env,
        check=False,
    )


def test_requires_a_release(stub_bin: Path) -> None:
    """Without an argument or DEV_SEED_RELEASE the script exits with usage."""
    result = _run(stub_bin)
    assert result.returncode == 2
    assert "No release given" in result.stderr


def test_rejects_malformed_release(stub_bin: Path) -> None:
    """A release without owner/repo@tag form is refused."""
    result = _run(stub_bin, "nonsense")
    assert result.returncode == 2


def test_seeds_with_gh_token(stub_bin: Path, tmp_path: Path) -> None:
    """The gh token is passed by environment, and not printed or put in argv."""
    result = _run(stub_bin, "me/snaps@snapshot")
    assert result.returncode == 0
    log = (tmp_path / "calls.log").read_text()
    assert "--release me/snaps@snapshot --token-env DEV_SEED_TOKEN" in log
    assert "tok=ghtoken123" in log
    assert "ghtoken123" not in result.stdout + result.stderr
    assert "--force" not in log


def test_env_token_and_release_win(stub_bin: Path, tmp_path: Path) -> None:
    """DEV_SEED_TOKEN and DEV_SEED_RELEASE are used when set; --force passes on."""
    result = _run(
        stub_bin,
        "--force",
        env={"DEV_SEED_RELEASE": "a/b@c", "DEV_SEED_TOKEN": "envtok"},  # nosec B105  # test value
    )
    assert result.returncode == 0
    log = (tmp_path / "calls.log").read_text()
    assert "--release a/b@c" in log
    assert "tok=envtok" in log
    assert "--force" in log


def test_reset_recreates_database_first(stub_bin: Path, tmp_path: Path) -> None:
    """--reset runs psql and migrate before seeding."""
    result = _run(stub_bin, "--reset", "a/b@c")
    assert result.returncode == 0
    lines = (tmp_path / "calls.log").read_text().splitlines()
    assert lines[0] == "psql"
    assert "migrate" in lines[1]
    assert "run_startup_hooks" in lines[3]
    assert "seed_dev_data" in lines[5]


def test_signed_out_gh_fails_clearly(stub_bin: Path) -> None:
    """An empty gh token gives the sign-in hint and does not seed."""
    _stub(stub_bin / "gh", "exit 1")
    result = _run(stub_bin, "a/b@c")
    assert result.returncode == 1
    assert "gh auth login" in result.stderr


def _uv_with_games(stub_bin: Path, tmp_path: Path) -> None:
    """Replace the uv stub with one whose games probe answers yes."""
    log = tmp_path / "calls.log"
    _stub(
        stub_bin / "uv",
        f'echo "uv $*" >> "{log}"; echo "tok=$DEV_SEED_TOKEN" >> "{log}"; '
        'case "$*" in *shell*) echo yes ;; esac',
    )


def test_existing_games_offer_a_reset(stub_bin: Path, tmp_path: Path) -> None:
    """With games present and a confirmed prompt, the script resets then seeds."""
    _uv_with_games(stub_bin, tmp_path)
    result = _run(stub_bin, "a/b@c")
    assert result.returncode == 0
    assert "already has games" in result.stderr
    log = (tmp_path / "calls.log").read_text()
    assert "psql" in log
    assert "seed_dev_data --release a/b@c" in log


def test_existing_games_with_force_skip_probe(stub_bin: Path, tmp_path: Path) -> None:
    """--force seeds over existing games without resetting."""
    _uv_with_games(stub_bin, tmp_path)
    result = _run(stub_bin, "--force", "a/b@c")
    assert result.returncode == 0
    log = (tmp_path / "calls.log").read_text()
    assert "psql" not in log
    assert "--force" in log
