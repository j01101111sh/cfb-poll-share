"""Tests for the ``run_scheduler`` management command."""

import signal
import threading

import pytest
from django.core.management import call_command
from django.test import override_settings

from core.management.commands import run_scheduler
from core.models import ScheduleState
from core.services.schedules import RecurringJob
from core.tests.support.task_backends import DATABASE_TASKS


@pytest.mark.django_db
def test_once_plans_every_declared_job() -> None:
    """A single tick records a state row for each declared recurring job."""
    with override_settings(TASKS=DATABASE_TASKS):
        call_command("run_scheduler", once=True)
    names = set(ScheduleState.objects.values_list("name", flat=True))
    assert {
        "core.worker_heartbeat",
        "core.fail_stale_tasks",
        "core.prune_task_results",
    } <= names


@override_settings(SCHEDULER_TICK_SECONDS=7)
def test_loop_uses_configured_interval_and_stops_on_sigterm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loop gets the configured interval, and SIGTERM sets its stop event."""
    seen: dict[str, float] = {}

    def fake_run_forever(
        jobs: dict[str, RecurringJob],
        *,
        interval_seconds: float,
        stop: threading.Event,
    ) -> None:
        """Record the interval, then deliver SIGTERM to the handler."""
        seen["interval"] = interval_seconds
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler)
        handler(signal.SIGTERM, None)
        seen["stopped"] = float(stop.is_set())

    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    monkeypatch.setattr(run_scheduler, "run_forever", fake_run_forever)
    try:
        call_command("run_scheduler")
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    assert seen == {"interval": 7.0, "stopped": 1.0}


def test_interval_option_overrides_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--interval`` wins over ``SCHEDULER_TICK_SECONDS``."""
    seen: list[float] = []

    def fake_run_forever(
        jobs: dict[str, RecurringJob],
        *,
        interval_seconds: float,
        stop: threading.Event,
    ) -> None:
        """Record the interval and return at once."""
        seen.append(interval_seconds)

    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    monkeypatch.setattr(run_scheduler, "run_forever", fake_run_forever)
    try:
        call_command("run_scheduler", interval=0.5)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    assert seen == [0.5]
