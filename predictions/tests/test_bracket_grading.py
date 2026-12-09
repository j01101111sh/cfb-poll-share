"""Tests for the real bracket, March Madness scoring and the baselines (E14-20)."""

from datetime import timedelta
from decimal import Decimal

import pytest

from predictions.models import BracketPick
from predictions.services.bracket_build import create_bracket
from predictions.services.bracket_formats import get_format
from predictions.services.bracket_grading import (
    BracketGrade,
    SlotStatus,
    chalk_picks,
    grade_bracket,
    grade_picks,
    vegas_picks,
)
from predictions.services.bracket_real import (
    game_winner,
    real_bracket,
)
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    BracketWorld,
    build_world,
    playoff_game,
)
from stats.tests.factories import BettingLineFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

DAY = timedelta(days=1)
FMT = get_format("cfp-12")


def _statuses(grades: BracketGrade) -> dict[str, SlotStatus]:
    """Return slot id to status for a BracketGrade."""
    return {item.slot: item.status for item in grades.slots}


def _play(world: BracketWorld, better: int, worse: int, *, upset: bool = False) -> None:
    """Play a game; the better seed hosts and wins unless ``upset``."""
    home_points, away_points = (3, 30) if upset else (30, 3)
    playoff_game(
        world.teams[better],
        world.teams[worse],
        start=LOCK_AT + DAY,
        home_points=home_points,
        away_points=away_points,
    )


def test_game_winner_needs_a_finished_scored_game() -> None:
    """Only a completed game with different scores has a winner."""
    world = build_world()
    pending = playoff_game(world.teams[5], world.teams[12], start=LOCK_AT)
    assert game_winner(pending) is None
    done = playoff_game(
        world.teams[6], world.teams[11], start=LOCK_AT, home_points=10, away_points=20
    )
    assert game_winner(done) == world.teams[11].pk
    tie = playoff_game(
        world.teams[7], world.teams[10], start=LOCK_AT, home_points=10, away_points=10
    )
    assert game_winner(tie) is None
    cancelled = playoff_game(
        world.teams[8], world.teams[9], start=LOCK_AT, home_points=1, away_points=0
    )
    cancelled.cancelled = True
    assert game_winner(cancelled) is None


def test_the_real_bracket_fills_in_as_games_finish() -> None:
    """A later slot has teams only once both feeders have a winner."""
    world = build_world()
    real = real_bracket(world.field, FMT)
    assert real["r2-1"].home == world.teams[1].pk
    assert real["r2-1"].away is None  # the 8 v 9 game is not played
    _play(world, 8, 9)
    real = real_bracket(world.field, FMT)
    assert real["r1-8v9"].winner == world.teams[8].pk
    assert real["r2-1"].away == world.teams[8].pk
    assert real["r2-1"].winner is None
    # Round two's game exists once scheduled; its winner moves on.
    playoff_game(
        world.teams[1],
        world.teams[8],
        start=LOCK_AT + 5 * DAY,
        home_points=40,
        away_points=7,
    )
    real = real_bracket(world.field, FMT)
    assert real["r2-1"].winner == world.teams[1].pk
    assert real["r3-top"].home == world.teams[1].pk
    assert real["r3-top"].away is None


def test_a_correct_pick_earns_its_rounds_points_and_a_wrong_one_nothing() -> None:
    """Chalk picks against one upset: 3 right in round one, 1 wrong."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    _play(world, 5, 12, upset=True)  # seed 12 wins
    for better, worse in ((6, 11), (7, 10), (8, 9)):
        _play(world, better, worse)
    grade = grade_bracket(bracket, FMT, real_bracket(world.field, FMT))
    statuses = _statuses(grade)
    assert statuses["r1-5v12"] is SlotStatus.WRONG
    assert [statuses[s] for s in ("r1-6v11", "r1-7v10", "r1-8v9")] == [
        SlotStatus.CORRECT
    ] * 3
    assert grade.earned == 30
    assert (grade.correct, grade.wrong) == (3, 1)
    assert grade.total_possible == 4 * 10 + 4 * 20 + 2 * 40 + 80


def test_a_pick_wins_points_only_for_the_game_it_really_wins() -> None:
    """The picked team won, though against a different opponent than picked."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    _play(world, 5, 12, upset=True)
    _play(world, 8, 9)
    # Quarterfinal 4 v (12, not 5): the model picked 4 to beat 5, and 4 does win.
    playoff_game(
        world.teams[4],
        world.teams[12],
        start=LOCK_AT + 5 * DAY,
        home_points=30,
        away_points=0,
    )
    grade = grade_bracket(bracket, FMT, real_bracket(world.field, FMT))
    assert _statuses(grade)["r2-4"] is SlotStatus.CORRECT
    assert grade.earned == 10 + 20  # the 8 v 9 pick, and the quarterfinal


def test_a_team_picked_deep_that_loses_early_earns_nothing_later() -> None:
    """Seed 5 is picked to win it all; it loses in round one, so every pick of it busts."""
    strengths = {seed: 700.0 - 25.0 * seed for seed in range(1, 13)}
    strengths[5] = 3000.0
    world = build_world(strengths)
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    picks = {pick.slot: pick for pick in BracketPick.objects.filter(bracket=bracket)}
    five = world.teams[5].pk
    assert [
        picks[s].picked_team_season_id
        for s in ("r1-5v12", "r2-4", "r3-top", "r4-final")
    ] == [five] * 4
    _play(world, 5, 12, upset=True)
    grade = grade_bracket(bracket, FMT, real_bracket(world.field, FMT))
    statuses = _statuses(grade)
    # Games not played yet are already lost for a team that is out.
    assert [statuses[s] for s in ("r1-5v12", "r2-4", "r3-top", "r4-final")] == [
        SlotStatus.WRONG
    ] * 4
    assert grade.earned == 0
    # What can still be earned excludes the busted picks: 80 + 40 + 20 are gone.
    assert grade.still_possible == grade.total_possible - (10 + 20 + 40 + 80)
    assert grade.best_case == grade.still_possible


def test_nothing_played_yet_is_all_pending() -> None:
    """Before the first game every pick is pending and nothing is earned."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    grade = grade_bracket(bracket, FMT, real_bracket(world.field, FMT))
    assert grade.pending == 11
    assert grade.earned == 0
    assert grade.best_case == grade.total_possible


def test_a_perfect_bracket_scores_every_point() -> None:
    """Chalk bracket, chalk results: 4*10 + 4*20 + 2*40 + 80 = 280."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    for better, worse in (
        (5, 12),
        (6, 11),
        (7, 10),
        (8, 9),
        (1, 8),
        (2, 7),
        (3, 6),
        (4, 5),
    ):
        _play(world, better, worse)
    _play(world, 1, 4)
    _play(world, 2, 3)
    _play(world, 1, 2)
    grade = grade_bracket(bracket, FMT, real_bracket(world.field, FMT))
    assert grade.earned == grade.total_possible == 280
    assert grade.pending == grade.wrong == 0


def test_the_committee_seed_baseline_is_a_chalk_bracket() -> None:
    """The better seed wins every game, advanced through the tree."""
    world = build_world()
    seeds = {seed: team.pk for seed, team in world.teams.items()}
    chalk = chalk_picks(FMT, seeds)
    assert chalk["r1-5v12"] == seeds[5]
    assert chalk["r2-4"] == seeds[4]
    assert chalk["r4-final"] == seeds[1]
    _play(world, 5, 12, upset=True)
    grade = grade_picks(FMT, chalk, real_bracket(world.field, FMT))
    assert _statuses(grade)["r1-5v12"] is SlotStatus.WRONG
    assert grade.earned == 0


def test_the_vegas_baseline_follows_the_favorite_of_each_real_game() -> None:
    """The favorite at kickoff is the pick; no line or no game is no call."""
    world = build_world()
    game = playoff_game(
        world.teams[5],
        world.teams[12],
        start=LOCK_AT + DAY,
        home_points=10,
        away_points=20,
    )
    BettingLineFactory.create(
        game=game, spread=Decimal("-6.5"), fetched_at=LOCK_AT - DAY
    )
    # A line fetched after kickoff must not be read.
    BettingLineFactory.create(
        game=game, provider="late", spread=Decimal("9.5"), fetched_at=LOCK_AT + 2 * DAY
    )
    real = real_bracket(world.field, FMT)
    picks = vegas_picks(FMT, real)
    assert picks["r1-5v12"] == world.teams[5].pk  # home favored
    assert picks["r1-6v11"] is None  # no game
    grade = grade_picks(FMT, picks, real)
    assert _statuses(grade)["r1-5v12"] is SlotStatus.WRONG  # 12 won
    assert grade.no_call == 10
    assert grade.earned == 0


def test_a_pickem_game_is_no_call_for_vegas() -> None:
    """A spread of zero names no favorite."""
    world = build_world()
    game = playoff_game(world.teams[8], world.teams[9], start=LOCK_AT + DAY)
    BettingLineFactory.create(
        game=game, spread=Decimal("0.0"), fetched_at=LOCK_AT - DAY
    )
    assert vegas_picks(FMT, real_bracket(world.field, FMT))["r1-8v9"] is None
