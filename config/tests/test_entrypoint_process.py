"""End-to-end tests that start the entrypoint as a real process.

Each test runs ``python -m config.entrypoint`` against the test database, the
way a container would, and checks what only a real process can show: the role
replaces the entrypoint (same PID), SIGTERM reaches it and stops it cleanly,
and a missing database ends the process with a clear error.
"""

import os
import select
import signal
import socket
import subprocess  # nosec B404  # runs this project's own entrypoint
import sys
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from django.conf import settings
from django.db import connection
from django.tasks import TaskResultStatus
from django.test import override_settings
from django_tasks_db.models import DBTaskResult

from core.tests.support.sample_tasks import sleep_then_return
from core.tests.support.task_backends import DATABASE_TASKS

BASE_DIR = Path(settings.BASE_DIR)
TIMEOUT_SECONDS = 30.0

pytestmark = pytest.mark.django_db(transaction=True)


def _database_url() -> str:
    """Return a URL for the test database, which the child process connects to."""
    db = settings.DATABASES["default"]
    user = quote(str(db["USER"]), safe="")
    password = quote(str(db["PASSWORD"]), safe="")
    host = db.get("HOST") or "localhost"
    port = db.get("PORT") or "5432"
    return f"postgres://{user}:{password}@{host}:{port}/{db['NAME']}"


def _child_env(data_dir: Path, **overrides: str) -> dict[str, str]:
    """Return the environment for an entrypoint process on the prod settings.

    Prod settings are what containers run, including the django-tasks-db backend
    the worker needs. Nothing here contacts Redis. Generated keys go to
    ``data_dir``.
    """
    return {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "DATA_DIR": str(data_dir),
        "SECRET_KEY": "entrypoint-test-only",  # nosec B105  # placeholder for a test process
        "APP_BASE_URL": "http://localhost:8000",
        "REDIS_URL": "redis://localhost:6379/0",
        "DATABASE_URL": _database_url(),
        "PYTHONUNBUFFERED": "1",
        **overrides,
    }


@pytest.fixture
def child_env(tmp_path: Path) -> dict[str, str]:
    """Free the test database for the child, which needs its own connection."""
    connection.close()
    return _child_env(tmp_path / "data")


def _start(args: list[str], env: dict[str, str]) -> subprocess.Popen[str]:
    """Start the entrypoint with ``args``, merging its stderr into stdout."""
    return subprocess.Popen(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-m", "config.entrypoint", *args],
        cwd=BASE_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _read_until(process: subprocess.Popen[str], marker: str) -> str:
    """Read the process's output until a line contains ``marker``."""
    assert process.stdout is not None
    seen: list[str] = []
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        ready, _, _ = select.select([process.stdout], [], [], 0.5)
        if not ready:
            continue
        line = process.stdout.readline()
        if not line:
            break
        seen.append(line)
        if marker in line:
            return "".join(seen)
    process.kill()
    pytest.fail(f"never saw {marker!r}; output was:\n{''.join(seen)}")


def test_scheduler_once_prepares_then_runs_the_role(child_env: dict[str, str]) -> None:
    """The role runs after preparation, with extra arguments passed through."""
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-m", "config.entrypoint", "scheduler", "--once"],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert output.index("Database is ready") < output.index(
        "Starting the scheduler role"
    )
    assert "Scheduler tick enqueued" in output


@pytest.mark.parametrize(
    ("role", "ready_marker"),
    [
        ("scheduler", "Scheduler started"),
        ("worker", "Starting worker"),
    ],
)
def test_sigterm_reaches_the_role_and_stops_it_cleanly(
    role: str, ready_marker: str, child_env: dict[str, str]
) -> None:
    """The role replaces the entrypoint, so SIGTERM to its PID stops it with code 0."""
    process = _start([role], child_env)
    try:
        _read_until(process, ready_marker)
        process.send_signal(signal.SIGTERM)
        assert process.wait(TIMEOUT_SECONDS) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_sigterm_lets_the_running_task_finish(child_env: dict[str, str]) -> None:
    """A worker stopped mid-task finishes that task before it exits."""
    with override_settings(TASKS=DATABASE_TASKS):
        result = sleep_then_return.enqueue(1.5)
    connection.close()
    process = _start(["worker", "--no-startup-delay"], child_env)
    try:
        _read_until(process, "Task started")
        process.send_signal(signal.SIGTERM)
        assert process.wait(TIMEOUT_SECONDS) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    row = DBTaskResult.objects.get(id=result.id)
    assert row.status == TaskResultStatus.SUCCESSFUL


def _get_over_unix_socket(path: Path, url: str) -> int:
    """Send ``GET url`` to an HTTP server on a Unix socket and return the status."""
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.settimeout(TIMEOUT_SECONDS)
        client.connect(str(path))
        client.sendall(f"GET {url} HTTP/1.0\r\nHost: localhost\r\n\r\n".encode())
        status_line = client.makefile("rb").readline().decode()
    finally:
        client.close()
    return int(status_line.split()[1])


def test_web_role_serves_then_stops_cleanly_on_sigterm(
    child_env: dict[str, str], tmp_path: Path
) -> None:
    """Gunicorn serves /healthz after preparation and exits 0 on SIGTERM."""
    sock = tmp_path / "web.sock"
    # Extra arguments reach Gunicorn; a Unix socket keeps the test off the network.
    process = _start(["web", "--bind", f"unix:{sock}", "--workers", "1"], child_env)
    try:
        _read_until(process, "Booting worker")
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while not sock.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert _get_over_unix_socket(sock, "/healthz") == 200
        process.send_signal(signal.SIGTERM)
        assert process.wait(TIMEOUT_SECONDS) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_dev_start_writes_the_startup_log_file(child_env: dict[str, str]) -> None:
    """On dev settings the start is also written to a file under ``DATA_DIR/logs``."""
    env = {**child_env, "DJANGO_SETTINGS_MODULE": "config.settings.dev"}
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-m", "config.entrypoint", "scheduler", "--once"],
        cwd=BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    [log] = (Path(env["DATA_DIR"]) / "logs").glob("startup-scheduler-*.log")
    assert f"Logging to {log}" in result.stdout
    text = log.read_text(encoding="utf-8")
    for line in (
        "PostgreSQL accepted a connection",
        "Operations to perform",
        "Running startup hook",
        "Database is ready",
        "Starting the scheduler role",
    ):
        assert line in text
    # The role's own output is not part of the file.
    assert "Scheduler tick enqueued" not in text


def test_exits_1_with_clear_error_when_database_never_answers(tmp_path: Path) -> None:
    """With nothing listening, the entrypoint gives up after DB_WAIT_SECONDS."""
    env = _child_env(
        tmp_path / "data",
        DATABASE_URL="postgres://nobody:nothing@127.0.0.1:9/none",
        DB_WAIT_SECONDS="1",
    )
    started = time.monotonic()
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-m", "config.entrypoint", "web"],
        cwd=BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert result.returncode == 1
    assert "PostgreSQL did not accept a connection within 1 seconds" in result.stderr
    assert "nothing" not in result.stderr
    assert time.monotonic() - started < TIMEOUT_SECONDS


def test_first_start_generates_keys_without_logging_them(tmp_path: Path) -> None:
    """With SECRET_KEY unset, the keys are saved with mode 0600 and never printed.

    The database is unreachable, so the process stops right after the hook and
    the settings have run, which is all this test needs.
    """
    data_dir = tmp_path / "data"
    env = _child_env(
        data_dir,
        SECRET_KEY="",  # nosec B106  # empty means unset
        DATABASE_URL="postgres://nobody:nothing@127.0.0.1:9/none",
        DB_WAIT_SECONDS="1",
    )
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-m", "config.entrypoint", "web"],
        cwd=BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    # Past the hook and the prod settings' required-variable check.
    assert result.returncode == 1, result.stderr
    output = result.stdout + result.stderr
    for name in ("secret_key", "field_encryption_key"):
        path = data_dir / name
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.read_text(encoding="ascii").strip() not in output
    assert f"Generated SECRET_KEY and saved it to {data_dir / 'secret_key'}" in output
