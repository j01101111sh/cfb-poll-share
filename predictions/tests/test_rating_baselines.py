"""Tests for the computer-rating and BCS-style baselines (#460)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from predictions.models import GradeResult
from predictions.services.grading import grade_picks
from predictions.services.picks import generate_picks
from predictions.services.rating_baselines import BCS_KEY, baseline_calls
from predictions.services.scorecard import build_scorecard
from predictions.tests.factories import GradeResultFactory, PredictiveModelFactory
from predictions.tests.test_picks import NOW, _pick, _upcoming, _world
from rankings.tests.support_results import SEASON
from stats.models import PollType, RatingSystem
from stats.tests.factories import PollEntryFactory, PollFactory, TeamRatingFactory

pytestmark = pytest.mark.django_db

BEFORE = NOW - timedelta(hours=2)
AFTER = NOW + timedelta(hours=2)


def _rate(team: object, system: str, value: float, stored_at: object = BEFORE) -> None:
    """Store one rating snapshot row for ``team``, first seen at ``stored_at``."""
    TeamRatingFactory.create(
        season_id=SEASON,
        team_season=team,
        system=system,
        value=value,
        first_seen_at=stored_at,
        available_from=stored_at,
    )


def test_higher_rating_is_the_call_and_a_tie_is_no_call() -> None:
    """Each system calls the higher-rated team; equal ratings make no call."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    alpha, bravo = fixture.teams["Alpha"], fixture.teams["Bravo"]
    _rate(alpha, RatingSystem.SP, 5.0)
    _rate(bravo, RatingSystem.SP, 9.0)
    _rate(alpha, RatingSystem.FPI, 2.0)
    _rate(bravo, RatingSystem.FPI, 2.0)
    calls = baseline_calls(game, NOW)
    # With only computer data, the BCS-style call follows the computer share.
    assert calls == {RatingSystem.SP: False, BCS_KEY: False}


def test_a_snapshot_stored_after_the_lock_is_never_used() -> None:
    """No lookahead: ratings first stored after the lock give no call."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    _rate(fixture.teams["Alpha"], RatingSystem.SP, 9.0, AFTER)
    _rate(fixture.teams["Bravo"], RatingSystem.SP, 1.0, AFTER)
    assert baseline_calls(game, NOW) == {}


def test_a_team_missing_from_the_snapshot_is_no_call() -> None:
    """A rating needs both teams; one rated team is not enough."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    _rate(fixture.teams["Alpha"], RatingSystem.SRS, 3.0)
    assert RatingSystem.SRS not in baseline_calls(game, NOW)


def test_bcs_call_blends_polls_and_computers_known_before_the_lock() -> None:
    """The BCS-style call averages the AP poll with the computer share."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    alpha, bravo = fixture.teams["Alpha"], fixture.teams["Bravo"]
    ap = PollFactory.create(season_id=SEASON, week=1, first_seen_at=BEFORE)
    PollEntryFactory.create(poll=ap, team_season=bravo, rank=2)
    PollEntryFactory.create(poll=ap, team_season=alpha, rank=10)
    _rate(alpha, RatingSystem.SP, 20.0)
    _rate(bravo, RatingSystem.SP, 10.0)
    # AP: Bravo 0.96 vs Alpha 0.64. Computer: Alpha 1.0 vs Bravo 0.96. Bravo leads.
    assert baseline_calls(game, NOW)[BCS_KEY] is False


def test_bcs_ignores_a_poll_first_seen_after_the_lock() -> None:
    """A later poll cannot move the call: the computer share decides alone."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    alpha, bravo = fixture.teams["Alpha"], fixture.teams["Bravo"]
    late = PollFactory.create(
        season_id=SEASON, week=2, poll_type=PollType.COACHES, first_seen_at=AFTER
    )
    PollEntryFactory.create(poll=late, team_season=bravo, rank=1)
    _rate(alpha, RatingSystem.SP, 20.0)
    _rate(bravo, RatingSystem.SP, 10.0)
    assert baseline_calls(game, NOW)[BCS_KEY] is True


def test_no_data_means_no_calls() -> None:
    """With no ratings or polls, nothing is stored (no guess)."""
    fixture, _model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    assert baseline_calls(game, NOW) == {}


def test_pick_stores_calls_and_grading_scores_them() -> None:
    """The calls are saved on the pick at lock and graded against the result."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    _rate(fixture.teams["Alpha"], RatingSystem.SP, 9.0)
    _rate(fixture.teams["Bravo"], RatingSystem.SP, 1.0)
    # A rating stored after the lock must not reach the saved call.
    _rate(fixture.teams["Alpha"], RatingSystem.FPI, 9.0, AFTER)
    _rate(fixture.teams["Bravo"], RatingSystem.FPI, 1.0, AFTER)
    generate_picks(model, now=NOW)
    pick = _pick(model, game)
    assert pick.baseline_calls == {RatingSystem.SP: True, BCS_KEY: True}
    game.home_points, game.away_points, game.completed = 10, 20, True
    game.save()
    grade_picks(game, "hash")
    result = GradeResult.objects.get(model=model, game=game)
    assert result.baseline_won == {RatingSystem.SP: False, BCS_KEY: False}
    # Re-grading from the saved calls is stable.
    grade_picks(game, "hash")
    assert GradeResult.objects.get(model=model, game=game).baseline_won == {
        RatingSystem.SP: False,
        BCS_KEY: False,
    }


def test_scorecard_scores_each_baseline_on_the_games_it_called() -> None:
    """The scorecard tallies model and baseline on the matched games."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    for su, won in ((True, True), (True, False), (False, False)):
        GradeResultFactory.create(
            pick__model=model, su_correct=su, baseline_won={RatingSystem.SP: won}
        )
    GradeResultFactory.create(pick__model=model, su_correct=True, baseline_won={})
    card = build_scorecard(model)
    (sp,) = card.rating_baselines
    assert (sp.label, sp.n, sp.model_correct, sp.baseline_correct) == ("SP+", 3, 2, 1)
