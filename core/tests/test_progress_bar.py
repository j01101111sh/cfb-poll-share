"""Tests for the command-line progress reporter."""

from io import StringIO

from django.core.management.base import OutputWrapper

from core.services.progress_bar import (
    PLAIN_INTERVAL,
    ProgressReporter,
    eta_seconds,
    format_duration,
    reporter_for,
)


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current fake time."""
        return self.now


def _reporter(*, is_tty: bool) -> tuple[ProgressReporter, list[str], FakeClock]:
    """Build a reporter that records what it writes."""
    out: list[str] = []
    clock = FakeClock()
    return ProgressReporter(out.append, is_tty, clock), out, clock


def test_format_duration_picks_a_readable_unit() -> None:
    """Seconds, minutes and hours each get a compact form."""
    assert format_duration(7.9) == "7s"
    assert format_duration(185) == "3m05s"
    assert format_duration(3720) == "1h02m"
    assert format_duration(-5) == "0s"


def test_eta_needs_progress_and_scales_with_pace() -> None:
    """No ETA at 0 done; a quarter done in 10s leaves 30s."""
    assert eta_seconds(0, 4, 10) is None
    assert eta_seconds(1, 4, 10) == 30


def test_bar_at_zero_partial_and_complete() -> None:
    """The line shows the percent and the label at each stage."""
    reporter, _, clock = _reporter(is_tty=False)
    reporter.update(0, 4, "starting")
    clock.now = 10
    assert reporter.line(0, 4, "starting").startswith("[" + "-" * 24 + "]   0%")
    partial = reporter.line(1, 4, "games")
    assert " 25% games" in partial
    assert "about 30s left" in partial
    complete = reporter.line(4, 4, "done")
    assert "100% done" in complete
    assert "left" not in complete


def test_plain_mode_has_no_control_characters_and_is_throttled() -> None:
    """Off a terminal, lines come now and then and carry no escapes or returns."""
    reporter, out, clock = _reporter(is_tty=False)
    reporter.update(1, 10, "a")
    clock.now = PLAIN_INTERVAL - 1
    reporter.update(2, 10, "b")  # too soon: skipped
    clock.now = PLAIN_INTERVAL + 1
    reporter.update(3, 10, "c")
    reporter.update(10, 10, "d")  # the last state always shows
    reporter.finish()
    assert len(out) == 3
    text = "".join(out)
    assert "\r" not in text
    assert "\x1b" not in text
    assert all(line.endswith("\n") for line in out)


def test_terminal_mode_redraws_one_line_and_finish_ends_it() -> None:
    """On a terminal each draw clears the line and finish adds the newline."""
    reporter, out, clock = _reporter(is_tty=True)
    reporter.update(1, 4, "a")
    clock.now = 1
    reporter.update(2, 4, "b")
    assert all(chunk.startswith("\r\x1b[2K") for chunk in out)
    reporter.finish()
    assert out[-1] == "\n"
    reporter.finish()  # nothing drawn since: no second newline
    assert out.count("\n") == 1


def test_reporter_for_follows_the_stream() -> None:
    """A StringIO is not a terminal, so the reporter falls back to plain lines."""
    stream = StringIO()
    reporter = reporter_for(OutputWrapper(stream))
    reporter.update(1, 2, "half")
    assert not reporter.is_tty
    assert "half" in stream.getvalue()
    assert stream.getvalue().endswith("\n")
