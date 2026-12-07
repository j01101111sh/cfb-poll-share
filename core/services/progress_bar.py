"""A small progress reporter for long management commands.

On a terminal it redraws one line with a bar, the item in progress, the elapsed
time and a rough ETA. Anywhere else (CI, a pipe, a redirected file) it writes
plain lines now and then, with no control characters, so logs stay readable.

The reporter writes to the command's output, never to the ``logging`` module,
so a bar can never end up in a per-run log file.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from django.core.management.base import OutputWrapper

# Characters in the drawn bar.
BAR_WIDTH = 24
# Seconds between plain lines when the output is not a terminal.
PLAIN_INTERVAL = 15.0
# Seconds between redraws on a terminal, so a fast loop does not flood it.
TTY_INTERVAL = 0.2


def format_duration(seconds: float) -> str:
    """Return ``seconds`` as ``42s``, ``3m05s`` or ``1h02m``."""
    whole = max(int(seconds), 0)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def eta_seconds(done: float, total: float, elapsed: float) -> float | None:
    """Return the seconds left at the pace so far, or None before any progress."""
    if done <= 0 or total <= 0:
        return None
    return elapsed * max(total - done, 0) / done


@dataclass(slots=True)
class ProgressReporter:
    """Report ``update(done, total, label)`` calls as a bar or as plain lines.

    ``emit`` writes raw text with no added newline. ``clock`` is injectable so
    tests need not sleep.
    """

    emit: Callable[[str], None]
    is_tty: bool
    clock: Callable[[], float] = time.monotonic
    _started: float | None = field(default=None, init=False)
    _last_emit: float | None = field(default=None, init=False)
    _drawn: bool = field(default=False, init=False)

    def line(self, done: float, total: float, label: str) -> str:
        """Return the one-line report for the current state."""
        now = self.clock()
        elapsed = now - (self._started if self._started is not None else now)
        fraction = min(max(done / total, 0.0), 1.0) if total > 0 else 1.0
        filled = round(BAR_WIDTH * fraction)
        bar = "#" * filled + "-" * (BAR_WIDTH - filled)
        eta = eta_seconds(done, total, elapsed)
        tail = f"elapsed {format_duration(elapsed)}"
        if eta is not None and fraction < 1.0:
            tail += f", about {format_duration(eta)} left"
        return f"[{bar}] {fraction:4.0%} {label} ({tail})"

    def update(
        self, done: float, total: float, label: str, *, force: bool = False
    ) -> None:
        """Show the new state; skips redraws that come too soon after the last.

        The final state (``done >= total``) is always shown, and so is any
        state passed with ``force``.
        """
        now = self.clock()
        if self._started is None:
            self._started = now
        finished = force or (total > 0 and done >= total)
        interval = TTY_INTERVAL if self.is_tty else PLAIN_INTERVAL
        if (
            not finished
            and self._last_emit is not None
            and now - self._last_emit < interval
        ):
            return
        self._last_emit = now
        text = self.line(done, total, label)
        if self.is_tty:
            # Return to the line start and clear it before redrawing.
            self.emit(f"\r\x1b[2K{text}")
            self._drawn = True
        else:
            self.emit(text + "\n")

    def finish(self) -> None:
        """End the redrawn line so later output starts on a fresh one."""
        if self.is_tty and self._drawn:
            self.emit("\n")
            self._drawn = False


def reporter_for(stdout: OutputWrapper) -> ProgressReporter:
    """Return a reporter that draws on ``stdout`` if it is a terminal."""
    return ProgressReporter(
        emit=lambda text: stdout.write(text, ending=""), is_tty=stdout.isatty()
    )
