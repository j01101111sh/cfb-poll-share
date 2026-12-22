"""Container entrypoint: prepare the database, then become the requested role.

Run as ``python -m config.entrypoint <role> [extra arguments]``, where role is
``web``, ``worker`` or ``scheduler``, or ``runserver`` for the development
stack (``compose.dev.yaml``). Extra arguments are passed on to the
role's command. The steps, in order:

1. Pre-setup hooks (``PRE_SETUP_HOOKS``) run before Django loads its settings,
   so they may set environment variables that the settings and the role read.
2. Django starts, waits for PostgreSQL, then migrates and runs the startup
   hooks in ``settings.STARTUP_HOOKS`` under an advisory lock
   (``core.services.startup``). In dev, everything from here until the role
   starts is also written to a file (``core.log.startup_file``).
3. The process replaces itself (``exec``) with the role's command, so the role
   is PID 1 and receives Docker's SIGTERM directly.
"""

import argparse
import logging
import os
import signal
import socket
import sys
from collections.abc import Sequence
from pathlib import Path
from types import FrameType
from typing import NoReturn

import django
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.utils.module_loading import import_string

from core.log.startup_file import startup_log_file
from core.services.startup import DatabaseUnavailableError, prepare_database

# Run with ``-m``, __name__ is "__main__", so the module path is spelled out.
logger = logging.getLogger("config.entrypoint")

BASE_DIR = Path(__file__).resolve().parent.parent
MANAGE_PY = BASE_DIR / "manage.py"
ROLES: tuple[str, ...] = ("web", "worker", "scheduler", "runserver")

# Where the development server listens inside its container.
RUNSERVER_ADDRESS = "0.0.0.0:8000"  # nosec B104  # inside the container; Compose publishes the port

# Dotted paths of callables run before Django is set up, in order. They cannot
# use settings or the database. A hook that finds the configuration unusable
# raises ImproperlyConfigured, and the entrypoint exits with its message.
PRE_SETUP_HOOKS: tuple[str, ...] = (
    # Generates SECRET_KEY and FIELD_ENCRYPTION_KEY into DATA_DIR when unset.
    "config.secret_keys.ensure_secret_keys",
)

# django-tasks-db rejects worker ids longer than this.
MAX_WORKER_ID_LENGTH = 64

# Exit codes: 1 when the database never answered, 2 when a pre-setup hook
# rejected the configuration, 128 + signal when stopped.
EXIT_DATABASE_UNAVAILABLE = 1
EXIT_CONFIGURATION_ERROR = 2


def role_command(role: str, extra: Sequence[str], *, hostname: str) -> list[str]:
    """Return the command line that runs ``role``, followed by ``extra``.

    Args:
        role: One of ``ROLES``.
        extra: Arguments appended to the role's command.
        hostname: The container's host name, used as the worker id.

    Raises:
        ValueError: If ``role`` is not one of ``ROLES``.
    """
    python = sys.executable
    match role:
        case "web":
            base = [
                python,
                "-m",
                "gunicorn",
                "--config",
                "python:config.gunicorn",
                "config.wsgi",
            ]
        case "worker":
            # --no-reload: never restart mid-task. The host name (the container
            # id under Docker) keeps worker ids unique and readable.
            base = [
                python,
                str(MANAGE_PY),
                "db_worker",
                "--queue-name",
                "*",
                "--no-reload",
                "--worker-id",
                hostname[:MAX_WORKER_ID_LENGTH],
            ]
        case "scheduler":
            base = [python, str(MANAGE_PY), "run_scheduler"]
        case "runserver":
            # Development only: Django's autoreloading server, with DEBUG from
            # the dev settings that compose.dev.yaml selects.
            base = [python, str(MANAGE_PY), "runserver", RUNSERVER_ADDRESS]
        case _:
            raise ValueError(
                f"Unknown role {role!r}; expected one of {', '.join(ROLES)}"
            )
    return [*base, *extra]


def parse_args(argv: Sequence[str]) -> tuple[str, list[str]]:
    """Return the role and the arguments to pass on to its command."""
    parser = argparse.ArgumentParser(
        prog="python -m config.entrypoint",
        description="Prepare the database, then run a container role.",
    )
    parser.add_argument("role", choices=ROLES, help="The role this container runs.")
    parser.add_argument(
        "extra",
        nargs=argparse.REMAINDER,
        help="Arguments passed on to the role's command.",
    )
    namespace = parser.parse_args(argv)
    # argparse returns Any; the choices and REMAINDER above guarantee strings.
    return str(namespace.role), [str(arg) for arg in namespace.extra]


def run_pre_setup_hooks(paths: Sequence[str]) -> None:
    """Run each pre-setup hook in order. They run before logging is configured."""
    for path in paths:
        hook: object = import_string(path)
        if not callable(hook):
            raise TypeError(f"Pre-setup hook {path} is not callable")
        hook()


def _exit_on_signal(signum: int, frame: FrameType | None) -> NoReturn:
    """Stop preparing and exit with the conventional 128 + signal code.

    As PID 1 the process would otherwise ignore SIGTERM, and ``docker stop``
    would wait for its timeout and then kill it. A migration interrupted here
    rolls back, because each one runs in a transaction.
    """
    logger.warning(
        "Received %s before the role started; exiting", signal.strsignal(signum)
    )
    raise SystemExit(128 + signum)


def setup_django() -> None:
    """Load the settings and apps, unless that already happened (as in tests).

    Everything imported at the top of this module is lazy, so the settings are
    first read here, after the pre-setup hooks.
    """
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
    if not apps.ready:
        django.setup()


def main(argv: Sequence[str] | None = None) -> int:
    """Prepare the database and exec the role. Returns only on failure."""
    role, extra = parse_args(sys.argv[1:] if argv is None else argv)
    signal.signal(signal.SIGTERM, _exit_on_signal)

    try:
        run_pre_setup_hooks(PRE_SETUP_HOOKS)
    except ImproperlyConfigured as error:
        # The message says what to fix; a traceback would add nothing.
        logger.error("%s Exiting.", error)
        return EXIT_CONFIGURATION_ERROR
    setup_django()

    with startup_log_file(role):
        try:
            prepare_database(settings.DB_WAIT_SECONDS)
        except DatabaseUnavailableError as error:
            # The cause is in the message; a traceback would add nothing.
            logger.error(
                "%s; exiting. Check DATABASE_URL and that PostgreSQL is running.",
                error,
            )
            return EXIT_DATABASE_UNAVAILABLE

        # The role opens its own connections; do not hand it this one's socket.
        connections.close_all()
        command = role_command(role, extra, hostname=socket.gethostname())
        logger.info("Starting the %s role", role)
    # Buffered output (migrate's, for one) is lost at exec unless flushed now.
    sys.stdout.flush()
    sys.stderr.flush()
    # exec resets the signal handler above, so the role installs its own.
    os.execv(command[0], command)  # nosec B606  # fixed interpreter, arguments from ROLES
    return 0  # pragma: no cover  # execv does not return


if __name__ == "__main__":
    sys.exit(main())
