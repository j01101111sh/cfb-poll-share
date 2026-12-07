"""Checks that the codespace Procfile only starts roles the entrypoint knows."""

from pathlib import Path

from config.entrypoint import ROLES

PROCFILE = Path(__file__).resolve().parents[2] / "Procfile.dev"


def _commands() -> dict[str, str]:
    """Return the process name to command mapping from ``Procfile.dev``."""
    result: dict[str, str] = {}
    for line in PROCFILE.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, command = line.partition(":")
            result[name.strip()] = command.strip()
    return result


def test_procfile_runs_every_app_process() -> None:
    """Web, worker, scheduler and the frontend watcher are all started."""
    assert set(_commands()) == {"web", "worker", "scheduler", "frontend"}


def test_procfile_roles_exist_in_entrypoint() -> None:
    """Each entrypoint command names a real role, so a rename fails here."""
    for command in _commands().values():
        if command.startswith("python -m config.entrypoint "):
            assert command.rsplit(" ", 1)[1] in ROLES
