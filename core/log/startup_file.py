"""The per-start log file of the container entrypoint (dev only).

When ``settings.COMMAND_LOG_DIR`` is set, each container start writes
``startup-<role>-<timestamp>.log`` there, with the same format and redaction as
:mod:`core.log.command_file`. Besides log records it holds what preparation
prints to stdout (``migrate``'s output) and the traceback of a failed start.

stderr is deliberately not copied: the admin bootstrap prints the setup token
there, and that token must never reach a file through logging. For the same
reason SQL logging (``django.db.backends``) is left out: its parameters hold the
token and the admin's password hash, which redaction cannot recognise.
"""

import io
import logging
import re
import sys
from collections.abc import Generator
from contextlib import contextmanager, redirect_stdout, suppress
from pathlib import Path
from typing import TextIO, override

from core.log.command_file import close_log_file, open_log_file
from core.log.redaction import redact

# Loggers that reach the console: the root, and ``django``, which does not
# propagate to it (see config.log_config).
_LOGGER_NAMES: tuple[str, ...] = ("", "django")

# The development server is the dev stack's web role.
_FILE_ROLES: dict[str, str] = {"runserver": "web"}

# ``migrate`` colours its headings when stdout is a terminal.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")

logger = logging.getLogger(__name__)


def _is_not_sql(record: logging.LogRecord) -> bool:
    """Return False for SQL log records, whose parameters can hold secrets."""
    return not record.name.startswith("django.db.backends")


class _StdoutCopy(io.TextIOBase):
    """Pass writes to the real stdout and copy them, redacted, into the file."""

    def __init__(self, console: TextIO, handler: logging.FileHandler) -> None:
        """Copy what is written to ``console`` into the file of ``handler``."""
        super().__init__()
        self._console = console
        self._handler = handler
        self._pending = ""

    @override
    def write(self, text: str) -> int:
        """Write ``text`` to the console, and each completed line to the file."""
        written = self._console.write(text)
        # Whole lines only, so a secret split across writes is still masked.
        lines = (self._pending + text).split("\n")
        self._pending = lines.pop()
        for line in lines:
            self._copy(line)
        return written

    @override
    def flush(self) -> None:
        """Flush the console; a partial line waits for its end."""
        self._console.flush()

    @override
    def isatty(self) -> bool:
        """Report whether the console is a terminal."""
        return self._console.isatty()

    def finish(self) -> None:
        """Write out a last line that never got its newline."""
        if self._pending:
            self._copy(self._pending)
            self._pending = ""

    def _copy(self, line: str) -> None:
        """Append one redacted line to the file; a full disk must not stop startup."""
        stream = self._handler.stream
        if stream is None:  # closed
            return
        with suppress(OSError):
            stream.write(f"{redact(_ANSI_ESCAPE.sub('', line))}\n")
            stream.flush()


@contextmanager
def startup_log_file(role: str) -> Generator[Path | None]:
    """Also write the startup of ``role`` to a new file inside the block.

    Yields the file's path, or ``None`` when no file could or should be written,
    in which case nothing about the output changes.
    """
    name = f"startup-{_FILE_ROLES.get(role, role)}"
    opened = open_log_file(name, kind="startup log")
    if opened is None:
        yield None
        return
    path, handler = opened
    handler.addFilter(_is_not_sql)
    loggers = [logging.getLogger(logger_name) for logger_name in _LOGGER_NAMES]
    for target in loggers:
        target.addHandler(handler)
    sys.stdout.write(f"Logging to {path}\n")
    copy = _StdoutCopy(sys.stdout, handler)
    try:
        with redirect_stdout(copy):
            yield path
    except Exception:
        copy.finish()
        # Straight to the file: the interpreter prints the traceback on the
        # console when the error leaves the entrypoint.
        handler.handle(
            logger.makeRecord(
                logger.name,
                logging.ERROR,
                __file__,
                0,
                "Startup failed",
                (),
                sys.exc_info(),
            )
        )
        raise
    finally:
        copy.finish()
        for target in loggers:
            target.removeHandler(handler)
        close_log_file(name, path, handler)
