"""Tests for the weekly in-season sync and the game-day status sync."""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta

import pytest

from core.services import runtime_settings, secret_settings
from stats.models import Game, SeasonType, SyncRun
from stats.services import sync_schedule
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_registry import GAMES, LINES, POLLS, SyncRegistry, SyncResult
from stats.tests.factories import GameFactory, SeasonFactory, SyncRunFactory

pytestmark = pytest.mark.django_db

SEASON = 2026
# Wednesday 2026-10-07 09:00 UTC is the default weekly slot.
SLOT = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
FIRST_SATURDAY = datetime(2026, 9, 5, 19, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start without environment overrides, with a key saved, and drop the cache."""
    for key in (
        "SYNC_ENABLED",
        "SYNC_WEEKLY_WEEKDAY",
        "SYNC_WEEKLY_HOUR_UTC",
        "SYNC_STATUS_INTERVAL_MINUTES",
        "CFBD_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    runtime_settings.invalidate_cache()
    secret_settings.set_secret("CFBD_API_KEY", "a-fake-key-for-tests")
    yield
    runtime_settings.invalidate_cache()


def make_season(finished_through: int, weeks: int = 14) -> None:
    """Create one game a week; weeks up to ``finished_through`` are completed."""
    season = SeasonFactory.create(year=SEASON)
    for week in range(1, weeks + 1):
        GameFactory.create(
            season=season,
            week=week,
            start_date=FIRST_SATURDAY + timedelta(weeks=week - 1),
            completed=week <= finished_through,
        )


class Recorder:
    """A stand-in for ``run_sync`` that records calls and saves runs."""

    def __init__(self, *, fail: bool = False) -> None:
        """Create a recorder; ``fail`` makes every run fail."""
        self.calls: list[tuple[SyncRun.Kind, int, int | None, tuple[str, ...]]] = []
        self.fail = fail
        self.now = SLOT

    def __call__(
        self,
        kind: SyncRun.Kind,
        season: int,
        week: int | None = None,
        *,
        resources: Sequence[str] | None = None,
        scheduled: bool = False,
    ) -> SyncRun:
        """Record the call, check it is marked scheduled, and save a finished run."""
        assert scheduled, "scheduler runs must be marked scheduled"
        names = tuple(resources or ())
        self.calls.append((kind, season, week, names))
        return SyncRunFactory.create(
            kind=kind,
            season=season,
            week=week,
            started_at=self.now,
            status=SyncRun.Status.FAILED if self.fail else SyncRun.Status.SUCCEEDED,
            completed_resources=[] if self.fail else list(names),
        )


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """Replace ``run_sync`` in the schedule module."""
    fake = Recorder()
    monkeypatch.setattr(sync_schedule, "run_sync", fake)
    return fake


def test_slot_is_the_latest_configured_weekday_and_hour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slot is the last Wednesday 09:00 UTC by default, and follows settings."""
    assert sync_schedule.weekly_slot(datetime(2026, 10, 9, 12, tzinfo=UTC)) == SLOT
    # Earlier the same Wednesday, the slot is still the week before.
    before = datetime(2026, 10, 7, 8, 59, tzinfo=UTC)
    assert sync_schedule.weekly_slot(before) == SLOT - timedelta(days=7)
    monkeypatch.setenv("SYNC_WEEKLY_WEEKDAY", "0")
    monkeypatch.setenv("SYNC_WEEKLY_HOUR_UTC", "5")
    assert sync_schedule.weekly_slot(datetime(2026, 10, 9, tzinfo=UTC)) == datetime(
        2026, 10, 5, 5, tzinfo=UTC
    )


def test_in_season_window() -> None:
    """The season runs from a week before the first kickoff to days after the last."""
    make_season(finished_through=0)
    last = FIRST_SATURDAY + timedelta(weeks=13)
    assert sync_schedule.in_season(FIRST_SATURDAY - timedelta(days=6), SEASON)
    assert not sync_schedule.in_season(FIRST_SATURDAY - timedelta(days=8), SEASON)
    assert sync_schedule.in_season(last + timedelta(days=2), SEASON)
    assert not sync_schedule.in_season(last + timedelta(days=4), SEASON)


def test_no_games_means_never_in_season() -> None:
    """With nothing stored the schedule makes no calls."""
    assert not sync_schedule.in_season(SLOT, SEASON)


def test_mid_season_steps() -> None:
    """The finished week, the week before it and next week's lines."""
    make_season(finished_through=5)
    steps = sync_schedule.weekly_steps(SEASON)
    assert [(step.week, GAMES in step.resources) for step in steps] == [
        (5, True),
        (4, True),
        (6, False),
    ]
    assert LINES in steps[2].resources
    assert POLLS in steps[0].resources


def test_first_finished_week_has_no_prior_week() -> None:
    """Week 1 has no week 0 to re-sync, so it gets two steps."""
    make_season(finished_through=1)
    assert [step.week for step in sync_schedule.weekly_steps(SEASON)] == [1, 2]


def test_before_kickoff_only_the_first_weeks_lines() -> None:
    """With no finished game yet, only the opening week's lines are loaded."""
    make_season(finished_through=0)
    steps = sync_schedule.weekly_steps(SEASON)
    assert [(step.week, step.resources) for step in steps] == [(1, (LINES,))]


def test_last_regular_week_has_nothing_ahead() -> None:
    """After the last unfinished week completes, the postseason takes over."""
    make_season(finished_through=13)
    steps = sync_schedule.weekly_steps(SEASON)
    assert [step.week for step in steps] == [13, 12, 14]
    make_season_complete = Game.objects.filter(week=14)
    make_season_complete.update(completed=True)
    steps = sync_schedule.weekly_steps(SEASON)
    assert [(step.week, LINES in step.resources) for step in steps] == [(None, True)]


def test_cancelled_games_do_not_hold_the_regular_season_open() -> None:
    """A cancelled, unfinished game is not waited for."""
    make_season(finished_through=14)
    GameFactory.create(
        season_id=SEASON,
        week=14,
        completed=False,
        cancelled=True,
        season_type=SeasonType.REGULAR,
    )
    assert [step.week for step in sync_schedule.weekly_steps(SEASON)] == [None]


def test_steps_skip_unregistered_resources() -> None:
    """A resource that is not registered is left out, and empty steps vanish."""
    make_season(finished_through=5)
    empty = SyncRegistry()
    assert sync_schedule.weekly_steps(SEASON, empty) == []
    partial = SyncRegistry()
    partial.register(GAMES, lambda context: SyncResult())
    steps = sync_schedule.weekly_steps(SEASON, partial)
    assert [(step.week, step.resources) for step in steps] == [
        (5, (GAMES,)),
        (4, (GAMES,)),
    ]


def test_weekly_sync_runs_each_step_once_per_slot(recorder: Recorder) -> None:
    """The first call runs every step; a second in the same slot does nothing."""
    make_season(finished_through=5)
    now = SLOT + timedelta(hours=1)
    runs = sync_schedule.run_weekly_sync(now)
    assert [(c[0], c[2]) for c in recorder.calls] == [
        (SyncRun.Kind.INCREMENTAL, 5),
        (SyncRun.Kind.INCREMENTAL, 4),
        (SyncRun.Kind.INCREMENTAL, 6),
    ]
    assert len(runs) == 3
    assert sync_schedule.run_weekly_sync(now + timedelta(hours=1)) == []
    assert len(recorder.calls) == 3


def test_weekly_sync_runs_again_next_week(recorder: Recorder) -> None:
    """A new slot runs the steps again."""
    make_season(finished_through=5)
    sync_schedule.run_weekly_sync(SLOT)
    Game.objects.filter(week=6).update(completed=True)
    recorder.now = SLOT + timedelta(days=7)
    sync_schedule.run_weekly_sync(SLOT + timedelta(days=7))
    assert [c[2] for c in recorder.calls[3:]] == [6, 5, 7]


def test_a_failed_step_stops_the_rest_and_is_retried(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure ends the call; later calls retry, up to three times a slot."""
    make_season(finished_through=5)
    recorder.fail = True
    assert len(sync_schedule.run_weekly_sync(SLOT)) == 1
    assert len(sync_schedule.run_weekly_sync(SLOT + timedelta(hours=1))) == 1
    assert len(sync_schedule.run_weekly_sync(SLOT + timedelta(hours=2))) == 1
    # Three failures this slot: give up until the next one.
    assert sync_schedule.run_weekly_sync(SLOT + timedelta(hours=3)) == []
    assert len(recorder.calls) == 3
    recorder.fail = False
    recorder.now = SLOT + timedelta(days=7)
    assert sync_schedule.run_weekly_sync(SLOT + timedelta(days=7))


def test_weekly_sync_defers_when_another_sync_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A held lock ends the call without a run."""
    make_season(finished_through=5)

    def busy(*args: object, **kwargs: object) -> SyncRun:
        """Pretend the advisory lock is taken."""
        raise SyncAlreadyRunningError

    monkeypatch.setattr(sync_schedule, "run_sync", busy)
    assert sync_schedule.run_weekly_sync(SLOT) == []


def test_weekly_sync_makes_no_calls_out_of_season(recorder: Recorder) -> None:
    """After the last game, nothing runs even in a weekly slot."""
    make_season(finished_through=14)
    now = datetime(2027, 3, 3, 9, 0, tzinfo=UTC)
    assert sync_schedule.run_weekly_sync(now) == []
    assert recorder.calls == []


def test_weekly_sync_needs_the_switch_and_a_key(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Syncs turned off, or no key, mean no runs."""
    make_season(finished_through=5)
    monkeypatch.setenv("SYNC_ENABLED", "false")
    assert sync_schedule.run_weekly_sync(SLOT) == []
    monkeypatch.delenv("SYNC_ENABLED")
    secret_settings.clear_secret("CFBD_API_KEY")
    runtime_settings.invalidate_cache()
    assert sync_schedule.run_weekly_sync(SLOT) == []
    assert recorder.calls == []


SATURDAY_KICKOFF = datetime(2026, 10, 3, 19, 0, tzinfo=UTC)


def test_status_scopes_cover_games_being_played() -> None:
    """Games from an hour before kickoff to six hours after, until final."""
    make_season(finished_through=0)
    Game.objects.filter(week=5).update(start_date=SATURDAY_KICKOFF)
    assert sync_schedule.status_scopes(SATURDAY_KICKOFF - timedelta(hours=2)) == []
    assert sync_schedule.status_scopes(SATURDAY_KICKOFF - timedelta(minutes=30)) == [
        (SEASON, 5)
    ]
    assert sync_schedule.status_scopes(SATURDAY_KICKOFF + timedelta(hours=5)) == [
        (SEASON, 5)
    ]
    assert sync_schedule.status_scopes(SATURDAY_KICKOFF + timedelta(hours=7)) == []
    Game.objects.filter(week=5).update(completed=True)
    assert sync_schedule.status_scopes(SATURDAY_KICKOFF + timedelta(hours=1)) == []


def test_postseason_status_is_season_wide() -> None:
    """The week filter only reaches the regular season, so bowls sync the season."""
    kickoff = datetime(2026, 12, 19, 17, 0, tzinfo=UTC)
    GameFactory.create(
        season=SeasonFactory.create(year=SEASON),
        season_type=SeasonType.POSTSEASON,
        week=1,
        start_date=kickoff,
    )
    assert sync_schedule.status_scopes(kickoff + timedelta(hours=1)) == [(SEASON, None)]


def test_status_sync_follows_the_interval(recorder: Recorder) -> None:
    """One games-only run, then none until the interval has passed."""
    make_season(finished_through=0)
    Game.objects.filter(week=5).update(start_date=SATURDAY_KICKOFF)
    now = SATURDAY_KICKOFF + timedelta(hours=1)
    recorder.now = now
    assert len(sync_schedule.run_status_sync(now)) == 1
    assert recorder.calls == [(SyncRun.Kind.STATUS, SEASON, 5, (GAMES,))]
    assert sync_schedule.run_status_sync(now + timedelta(minutes=20)) == []
    # A tick a few seconds early still counts as the interval.
    assert sync_schedule.run_status_sync(now + timedelta(minutes=29, seconds=30))
    assert len(recorder.calls) == 2


def test_status_interval_is_a_setting(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A longer interval spaces the runs out."""
    monkeypatch.setenv("SYNC_STATUS_INTERVAL_MINUTES", "60")
    make_season(finished_through=0)
    Game.objects.filter(week=5).update(start_date=SATURDAY_KICKOFF)
    now = SATURDAY_KICKOFF + timedelta(hours=1)
    recorder.now = now
    sync_schedule.run_status_sync(now)
    assert sync_schedule.run_status_sync(now + timedelta(minutes=30)) == []
    assert sync_schedule.run_status_sync(now + timedelta(minutes=60))


def test_status_sync_makes_no_calls_without_games_or_a_key(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No game in play, syncs off, or no key: nothing runs."""
    make_season(finished_through=5)
    assert sync_schedule.run_status_sync(SLOT) == []
    Game.objects.filter(week=6).update(start_date=SATURDAY_KICKOFF)
    monkeypatch.setenv("SYNC_ENABLED", "false")
    assert sync_schedule.run_status_sync(SATURDAY_KICKOFF) == []
    monkeypatch.delenv("SYNC_ENABLED")
    secret_settings.clear_secret("CFBD_API_KEY")
    runtime_settings.invalidate_cache()
    assert sync_schedule.run_status_sync(SATURDAY_KICKOFF) == []
    assert recorder.calls == []
