"""Tests for the container entrypoint (``python -m config.entrypoint <role>``)."""

import signal
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from config import entrypoint
from config.entrypoint import MANAGE_PY, main, parse_args, role_command
from core.services.startup import DatabaseUnavailableError

ExecCall = tuple[str, list[str]]


def test_web_role_runs_gunicorn_with_project_config() -> None:
    """``web`` runs Gunicorn from this interpreter with ``config.gunicorn``."""
    assert role_command("web", [], hostname="abc") == [
        sys.executable,
        "-m",
        "gunicorn",
        "--config",
        "python:config.gunicorn",
        "config.wsgi",
    ]


def test_worker_role_serves_every_queue_without_reload() -> None:
    """``worker`` runs ``db_worker`` on all queues, named after the host (ADR 0003)."""
    assert role_command("worker", [], hostname="c0ffee") == [
        sys.executable,
        str(MANAGE_PY),
        "db_worker",
        "--queue-name",
        "*",
        "--no-reload",
        "--worker-id",
        "c0ffee",
    ]


def test_worker_id_is_cut_to_what_django_tasks_db_accepts() -> None:
    """A long host name is shortened to 64 characters, the worker id limit."""
    command = role_command("worker", [], hostname="h" * 100)
    assert command[-1] == "h" * 64


def test_scheduler_role_runs_run_scheduler() -> None:
    """``scheduler`` runs the in-house scheduler command."""
    assert role_command("scheduler", [], hostname="x") == [
        sys.executable,
        str(MANAGE_PY),
        "run_scheduler",
    ]


def test_runserver_role_listens_on_every_interface() -> None:
    """``runserver`` (the dev stack's web role) binds port 8000 inside the container."""
    assert role_command("runserver", [], hostname="x") == [
        sys.executable,
        str(MANAGE_PY),
        "runserver",
        "0.0.0.0:8000",
    ]


def test_extra_arguments_are_passed_on() -> None:
    """Arguments after the role reach the role's command unchanged."""
    assert role_command("scheduler", ["--once"], hostname="x")[-1] == "--once"


def test_unknown_role_is_rejected() -> None:
    """``role_command`` refuses roles it does not know."""
    with pytest.raises(ValueError, match="Unknown role 'cron'"):
        role_command("cron", [], hostname="x")


def test_parse_args_keeps_options_for_the_role() -> None:
    """Options after the role belong to the role, not to the entrypoint."""
    assert parse_args(["worker", "--batch", "--max-tasks", "1"]) == (
        "worker",
        ["--batch", "--max-tasks", "1"],
    )


def test_parse_args_requires_a_known_role(capsys: pytest.CaptureFixture[str]) -> None:
    """A missing or unknown role exits with a usage error that lists the roles."""
    with pytest.raises(SystemExit) as excinfo:
        parse_args(["cron"])
    assert excinfo.value.code == 2
    assert "web" in capsys.readouterr().err


def test_sigterm_before_the_role_starts_exits_143() -> None:
    """While preparing, SIGTERM exits with 128 + 15 instead of being ignored as PID 1."""
    with pytest.raises(SystemExit) as excinfo:
        entrypoint._exit_on_signal(signal.SIGTERM, None)
    assert excinfo.value.code == 143


def test_pre_setup_hooks_run_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pre-setup hooks are imported by path and called in order."""
    calls: list[str] = []

    def fake_import(path: str) -> object:
        """Return a hook that records its path."""
        return lambda: calls.append(path)

    monkeypatch.setattr(entrypoint, "import_string", fake_import)
    entrypoint.run_pre_setup_hooks(["a.first", "b.second"])
    assert calls == ["a.first", "b.second"]


def test_pre_setup_hooks_must_be_callable() -> None:
    """A pre-setup hook path that names a non-callable fails loudly."""
    with pytest.raises(TypeError, match="not callable"):
        entrypoint.run_pre_setup_hooks(
            ["core.tests.support.startup_hooks.NOT_CALLABLE"]
        )


@pytest.fixture
def exec_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[list[ExecCall]]:
    """Record ``os.execv`` instead of replacing the test process, and keep signals.

    The secret key hook writes to a temporary ``DATA_DIR``, and the keys it
    exports are removed from the environment again afterwards.
    """
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    for name in ("SECRET_KEY", "FIELD_ENCRYPTION_KEY"):
        # Empty counts as unset, and monkeypatch removes the exported key after.
        monkeypatch.setenv(name, "")
    calls: list[ExecCall] = []

    def fake_execv(path: str, args: Sequence[str]) -> None:
        """Record the exec."""
        calls.append((path, list(args)))

    monkeypatch.setattr(entrypoint.os, "execv", fake_execv)
    previous = signal.getsignal(signal.SIGTERM)
    yield calls
    signal.signal(signal.SIGTERM, previous)


@override_settings(DB_WAIT_SECONDS=12)
def test_main_prepares_then_execs_the_role(
    monkeypatch: pytest.MonkeyPatch, exec_calls: list[ExecCall]
) -> None:
    """``main`` prepares the database with ``DB_WAIT_SECONDS``, then execs the role."""
    waits: list[float] = []
    monkeypatch.setattr(entrypoint, "prepare_database", waits.append)
    monkeypatch.setattr(entrypoint.socket, "gethostname", lambda: "box")
    main(["worker", "--batch"])
    assert waits == [12]
    expected = role_command("worker", ["--batch"], hostname="box")
    assert exec_calls == [(expected[0], expected)]
    # Until the exec, SIGTERM is handled rather than ignored.
    assert signal.getsignal(signal.SIGTERM) is entrypoint._exit_on_signal


def test_main_exits_1_with_clear_log_when_database_never_answers(
    monkeypatch: pytest.MonkeyPatch,
    exec_calls: list[ExecCall],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No database within the wait: exit code 1, one clear error, no role started."""

    def unavailable(seconds: float) -> None:
        """Fail as the real preparation does."""
        raise DatabaseUnavailableError(
            "PostgreSQL did not accept a connection within 3 seconds"
        )

    monkeypatch.setattr(entrypoint, "prepare_database", unavailable)
    assert main(["web"]) == 1
    assert exec_calls == []
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert errors == [
        "PostgreSQL did not accept a connection within 3 seconds; exiting. "
        "Check DATABASE_URL and that PostgreSQL is running."
    ]


def test_secret_key_hook_is_registered() -> None:
    """The first-run secret key hook runs before Django loads (E3-02)."""
    assert "config.secret_keys.ensure_secret_keys" in entrypoint.PRE_SETUP_HOOKS


def test_main_generates_missing_keys_before_preparing(
    monkeypatch: pytest.MonkeyPatch, exec_calls: list[ExecCall], tmp_path: Path
) -> None:
    """With no keys set, ``main`` writes both key files before the database step."""
    seen: list[bool] = []

    def prepare(seconds: float) -> None:
        """Record whether the key files exist by the time the database is prepared."""
        seen.append((tmp_path / "data" / "secret_key").is_file())

    monkeypatch.setattr(entrypoint, "prepare_database", prepare)
    main(["web"])
    assert seen == [True]
    assert (tmp_path / "data" / "field_encryption_key").is_file()


def test_main_exits_2_when_a_pre_setup_hook_rejects_the_configuration(
    monkeypatch: pytest.MonkeyPatch,
    exec_calls: list[ExecCall],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A hook's ImproperlyConfigured ends startup with code 2 and its message."""

    def reject() -> None:
        """Fail as the secret key hook does on an unwritable volume."""
        raise ImproperlyConfigured("Cannot save a generated key to /data/secret_key.")

    prepared: list[float] = []
    monkeypatch.setattr(entrypoint, "import_string", lambda path: reject)
    monkeypatch.setattr(entrypoint, "prepare_database", prepared.append)
    assert main(["web"]) == entrypoint.EXIT_CONFIGURATION_ERROR == 2
    assert prepared == []
    assert exec_calls == []
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert errors == ["Cannot save a generated key to /data/secret_key. Exiting."]
