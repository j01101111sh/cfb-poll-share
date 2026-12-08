"""Tests for the season replay harness (E9-07), on a fake clock."""

from datetime import datetime, timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from pytest_django.fixtures import Settings

from predictions.models import GradedScore, GradeResult, Pick, PredictiveModel
from predictions.services import replay
from predictions.services.lock_sweep import SweepSummary, run_lock_sweep
from predictions.tests.factories import (
    GradeResultFactory,
    PickFactory,
    PredictiveModelFactory,
)
from predictions.tests.support_replay import build_season
from rankings.tests.support_results import SEASON
from stats.models import BettingLine, Game, TeamGameStat
from stats.services import sync_teams as teams_module

pytestmark = pytest.mark.django_db


class _Rollback(Exception):  # noqa: N818  # a signal to undo a run, not an error
    """Raised to undo a replay inside a test."""


def _kickoff(game: Game) -> datetime:
    """Return a game's kickoff, which every test game has."""
    assert game.start_date is not None
    return game.start_date


def _replayed() -> replay.ReplayReport:
    """Replay the test season and keep the result."""
    return replay.run_replay(SEASON)


def _undone() -> replay.ReplayReport:
    """Replay the test season and roll the database back afterwards."""
    report: replay.ReplayReport | None = None
    try:
        with transaction.atomic():
            report = replay.run_replay(SEASON)
            raise _Rollback
    except _Rollback:
        pass
    assert report is not None
    return report


def test_replay_locks_every_game_and_grades_the_ones_with_data() -> None:
    """Week 1 has no earlier games to score from; weeks 2 and 3 get picks."""
    build_season()
    report = _replayed()
    assert report.games == 6
    assert report.weeks == 3
    assert report.picks == 4
    assert report.no_picks == 2
    assert report.missed_locks == 0
    # Every game is final again and graded, including the no-pick ones.
    assert report.graded_games == 6
    assert GradedScore.objects.count() == 6
    assert Game.objects.filter(completed=True).count() == 6
    assert GradeResult.objects.count() == 6


def test_every_graded_pick_locked_before_its_kickoff() -> None:
    """The audit's main rule, checked here directly from the stored rows."""
    build_season()
    _replayed()
    assert Pick.objects.count() == 6
    for pick in Pick.objects.select_related("game"):
        assert pick.created_at < _kickoff(pick.game)
        assert pick.created_at >= _kickoff(pick.game) - timedelta(minutes=60)
    assert not replay.audit(PredictiveModel.objects.get())


def test_results_and_box_scores_are_hidden_until_the_game_ends() -> None:
    """No lock sweep sees a result or box score from a game that has not ended."""
    build_season()
    seen: list[int] = []

    def checked(*args: object, **kwargs: object) -> SweepSummary:
        """Run the real sweep after asserting nothing from the future is visible."""
        now = timezone.now()
        horizon = now - replay.FINAL_DELAY
        assert not Game.objects.filter(completed=True, start_date__gt=horizon).exists()
        assert not TeamGameStat.objects.filter(game__start_date__gt=horizon).exists()
        seen.append(Game.objects.filter(completed=True).count())
        return run_lock_sweep()

    with mock.patch.object(replay, "run_lock_sweep", side_effect=checked):
        _replayed()
    # The walk really did put results back as it went.
    assert seen[0] == 0
    assert max(seen) > 0


def test_lines_are_moved_back_to_before_their_game() -> None:
    """A line the seed stamped "now" reads as fetched a day before kickoff."""
    build_season()
    BettingLine.objects.update(fetched_at=timezone.now() + timedelta(days=400))
    _replayed()
    for line in BettingLine.objects.select_related("game"):
        assert line.fetched_at == _kickoff(line.game) - replay.LINE_LEAD


def test_a_second_run_gives_identical_grades() -> None:
    """The same data walked twice produces the same digest."""
    build_season()
    first = _undone()
    second = _undone()
    assert first.digest == second.digest
    assert first.grade_results == second.grade_results == 6


def test_rolled_back_replay_leaves_the_season_as_it_was() -> None:
    """An undone run puts back results and box scores and leaves no model."""
    build_season()
    stats_before = TeamGameStat.objects.count()
    _undone()
    assert Game.objects.filter(completed=True).count() == 6
    assert TeamGameStat.objects.count() == stats_before
    assert not PredictiveModel.objects.exists()
    assert not GradedScore.objects.exists()


def test_a_pick_changed_after_locking_is_caught() -> None:
    """Tampering with a locked pick between sweeps fails the replay."""
    build_season()
    calls = {"n": 0}

    def tampering(*args: object, **kwargs: object) -> SweepSummary:
        """Run the sweep, then nudge a locked pick's margin on later calls."""
        summary = run_lock_sweep()
        calls["n"] += 1
        if calls["n"] > 3:
            Pick.objects.filter(status="pick").update(margin=F("margin") + 1)
        return summary

    with (
        mock.patch.object(replay, "run_lock_sweep", side_effect=tampering),
        pytest.raises(replay.ReplayIntegrityError) as caught,
    ):
        _replayed()
    assert any("changed after locking" in v for v in caught.value.violations)


def test_a_failed_sweep_fails_the_replay() -> None:
    """A sweep that reports a failed model is a violation, not a shrug."""
    build_season()
    failed = SweepSummary(models=1, picks=0, no_picks=0, missed=0, failed_models=1)
    with (
        mock.patch.object(replay, "run_lock_sweep", return_value=failed),
        pytest.raises(replay.ReplayIntegrityError),
    ):
        _replayed()


def test_audit_flags_a_pick_made_at_kickoff() -> None:
    """A pick created at or after its kickoff is a violation."""
    games = build_season()
    model = PredictiveModelFactory.create()
    pick = PickFactory.create(model=model, game=games[0])
    Pick.objects.filter(pk=pick.pk).update(created_at=_kickoff(games[0]))
    violations = replay.audit(model)
    assert len(violations) == 1
    assert "locked at" in violations[0]


def test_audit_flags_data_newer_than_the_pick() -> None:
    """A pick whose scores used data cut off after it was made is a violation."""
    games = build_season()
    model = PredictiveModelFactory.create()
    pick = PickFactory.create(model=model, game=games[0])
    Pick.objects.filter(pk=pick.pk).update(
        created_at=_kickoff(games[0]) - timedelta(hours=2)
    )
    pick.home_snapshot.cutoff = _kickoff(games[0]) - timedelta(hours=1)
    pick.home_snapshot.save(update_fields=["cutoff"])
    assert any("after it was made" in v for v in replay.audit(model))


def test_audit_flags_a_grade_before_the_game_is_final() -> None:
    """A grade on a game that is not final breaks the rule."""
    games = build_season()
    model = PredictiveModelFactory.create()
    pick = PickFactory.create(model=model, game=games[0])
    Pick.objects.filter(pk=pick.pk).update(
        created_at=_kickoff(games[0]) - timedelta(hours=2)
    )
    Game.objects.filter(pk=games[0].pk).update(completed=False)
    GradeResultFactory.create(pick=pick)
    assert any("before it was final" in v for v in replay.audit(model))


def test_a_season_with_no_games_cannot_be_replayed() -> None:
    """An empty database is a clear error, not a silent pass."""
    with pytest.raises(replay.ReplayError, match="seed it first"):
        replay.run_replay(2031)


def test_a_season_already_replayed_and_kept_is_refused() -> None:
    """Grading from an earlier kept run would hide this run's picks."""
    build_season()
    _replayed()
    with pytest.raises(replay.ReplayError, match="already has graded"):
        replay.run_replay(SEASON)


def _run_command(*args: str) -> str:
    """Run ``replay_season`` and return what it printed."""
    out = StringIO()
    call_command("replay_season", *args, stdout=out, stderr=StringIO())
    return out.getvalue()


def test_command_replays_twice_and_reports_identical_grades() -> None:
    """The command runs the season twice and says the grades matched."""
    build_season()
    output = _run_command(str(SEASON))
    assert "Second run gave identical grades." in output
    assert output.count("Replayed 2031") == 2
    # Nothing is kept by default.
    assert not PredictiveModel.objects.exists()


def test_command_keep_leaves_the_last_run() -> None:
    """--keep persists the final run so its grades can be looked at."""
    build_season()
    _run_command(str(SEASON), "--keep")
    assert GradeResult.objects.count() == 6


def test_command_single_skips_the_repeat() -> None:
    """--single runs one replay and does not compare."""
    build_season()
    output = _run_command(str(SEASON), "--single")
    assert output.count("Replayed 2031") == 1
    assert "identical" not in output


def test_command_fails_on_an_integrity_violation() -> None:
    """A broken rule is a non-zero exit with the violations printed."""
    build_season()
    failed = SweepSummary(models=1, picks=0, no_picks=0, missed=0, failed_models=1)
    with (
        mock.patch.object(replay, "run_lock_sweep", return_value=failed),
        pytest.raises(CommandError, match="violation"),
    ):
        _run_command(str(SEASON))


def test_command_refuses_outside_dev_and_test_settings(
    settings: Settings,
) -> None:
    """Replay rewrites game rows, so production settings are refused."""
    build_season()
    settings.SETTINGS_MODULE = "config.settings.prod"
    with pytest.raises(CommandError, match="Refusing"):
        _run_command(str(SEASON))


def test_command_replays_the_committed_recording_from_an_empty_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default fixture set loads and replays end to end, twice, with no network."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)
    output = _run_command()
    assert "Loaded season 2025" in output
    assert "Second run gave identical grades." in output
    assert "0 CFBD calls" in output
    assert Game.objects.filter(season_id=2025).exists()
