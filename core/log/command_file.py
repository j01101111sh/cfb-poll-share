"""Per-run log files for management commands (dev only).

When ``settings.COMMAND_LOG_DIR`` is set, a command that uses
:class:`FileLoggedCommand` also writes its log records to a fresh file there.
The file gets the same text format and the same request-id and redaction
filters as the console handler, so secrets never reach it.
"""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast, override

from django.conf import settings
from django.core.management.base import BaseCommand, OutputWrapper

from config.log_config import TEXT_FORMAT
from core.log.filters import RequestIdFilter, SecretRedactionFilter
from core.log.formatters import TextFormatter

logger = logging.getLogger(__name__)

# Files kept per command; older ones are deleted when a new run starts.
KEEP_LOG_FILES = 20


def prune_logs(directory: Path, command: str, keep: int = KEEP_LOG_FILES) -> None:
    """Delete all but the newest ``keep`` log files of ``command``.

    File names embed a sortable UTC timestamp, so name order is age order.
    """
    files = sorted(directory.glob(f"{command}-*.log"))
    for old in files[: max(len(files) - keep, 0)]:
        old.unlink(missing_ok=True)


def open_log_file(
    name: str, *, kind: str = "command log"
) -> tuple[Path, logging.FileHandler] | None:
    """Open ``COMMAND_LOG_DIR/<name>-<timestamp>.log`` for log records.

    Returns the path and a handler that formats and redacts like the console
    handler, or ``None`` when the setting is unset or the directory is
    unwritable (a warning naming ``kind`` is logged; the caller carries on).
    The caller adds
    the handler to its loggers and passes it to :func:`close_log_file`.
    """
    directory = cast("Path | None", settings.COMMAND_LOG_DIR)
    if directory is None:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"{name}-{stamp}.log"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
    except OSError as error:
        logger.warning("Cannot write %s under %s: %s", kind, directory, error)
        return None
    # Same order as the console handler: add the id, then mask every field.
    handler.addFilter(RequestIdFilter())
    handler.addFilter(SecretRedactionFilter())
    handler.setFormatter(TextFormatter(TEXT_FORMAT, time_zone=settings.LOG_TIME_ZONE))
    return path, handler


def close_log_file(name: str, path: Path, handler: logging.FileHandler) -> None:
    """Close ``handler`` and prune old ``name`` logs, never failing the caller."""
    try:
        handler.close()
        prune_logs(path.parent, name)
    except OSError as error:
        logger.warning("Could not tidy the log files in %s: %s", path.parent, error)


@contextmanager
def command_log_file(command: str, stdout: OutputWrapper) -> Generator[Path | None]:
    """Log to ``COMMAND_LOG_DIR/<command>-<timestamp>.log`` inside the block.

    Yields the file's path, or ``None`` when no file could or should be written.
    """
    opened = open_log_file(command)
    if opened is None:
        yield None
        return
    path, handler = opened
    root = logging.getLogger()
    root.addHandler(handler)
    stdout.write(f"Logging to {path}")
    try:
        yield path
    finally:
        root.removeHandler(handler)
        close_log_file(command, path, handler)


class FileLoggedCommand(BaseCommand):
    """Base command that mirrors its log to a file when ``COMMAND_LOG_DIR`` is set."""

    @override
    def execute(
        self, *args: Any, **options: Any
    ) -> str | None:  # signature fixed by BaseCommand
        """Run the command with its log also written to a per-run file."""
        command = self.__class__.__module__.rsplit(".", 1)[-1]
        with command_log_file(command, self.stdout):
            output = super().execute(*args, **options)
        return cast("str | None", output)
