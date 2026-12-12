"""Tests for the stored rest-of-season projection and its task (#502)."""

from datetime import timedelta

import pytest

from predictions.models import GradeResult, Pick, SeasonProjection
from predictions.services.season_projection import compute_projection, read_projection
from predictions.tasks.project_season import project_season
from predictions.tests.support_locks import KICKOFF, upcoming, world
from rankings.tests.support_results import SEASON, week_start
from stats.models import Game, TeamGameStat

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

# After week 1 was played, before the week 2 kickoff.
EARLY = KICKOFF - timedelta(days=1)


def _finish_week_one() -> None:
    """Mark the week 1 games final so they count as results."""
    Game.objects.filter(week=1).update(completed=True, home_points=30, away_points=10)


def test_projection_is_stored_and_replaced_in_place() -> None:
    """Recomputing updates the one row for the model and season."""
    fixture, model = world()
    _finish_week_one()
    upcoming(fixture, "Alpha", "Charlie")
    first = compute_projection(model, SEASON, as_of=EARLY, runs=200)
    second = compute_projection(model, SEASON, as_of=EARLY, runs=200)
    assert first.pk == second.pk
    assert SeasonProjection.objects.count() == 1
    view = read_projection(model, SEASON)
    assert view is not None
    rows = {row.school: row for row in view.rows}
    # Alpha is rated far above Charlie, and both won their week 1 games.
    assert rows["Alpha"].wins == 1
    assert rows["Alpha"].expected_wins > rows["Charlie"].expected_wins


def test_same_seed_reproduces_the_stored_result() -> None:
    """Two runs with one seed store identical odds."""
    fixture, model = world()
    _finish_week_one()
    upcoming(fixture)
    first = compute_projection(model, SEASON, as_of=EARLY, runs=100, seed=3).result
    second = compute_projection(model, SEASON, as_of=EARLY, runs=100, seed=3).result
    assert first == second


def test_no_lookahead_ratings_ignore_games_after_as_of() -> None:
    """Stats from a game that kicks off after ``as_of`` cannot change the result."""
    fixture, model = world()
    _finish_week_one()
    game = upcoming(fixture)
    before = compute_projection(model, SEASON, as_of=EARLY, runs=100).result
    # Give the future game huge box-score values for the weakest team.
    for stat in (fixture.points, fixture.allowed):
        TeamGameStat.objects.create(
            game=game,
            team_season=fixture.teams["Charlie"],
            stat_definition=stat,
            value=10_000,
        )
    after = compute_projection(model, SEASON, as_of=EARLY, runs=100).result
    assert before == after


def test_before_any_game_nothing_is_rated() -> None:
    """With an as_of before week 1, games are left out, never guessed."""
    fixture, model = world()
    upcoming(fixture)
    projection = compute_projection(
        model, SEASON, as_of=week_start(1) - timedelta(days=1), runs=20
    )
    assert projection.games_simulated == 0
    assert projection.games_unmodeled > 0


def test_projection_makes_no_picks_and_no_grades() -> None:
    """A projection is never a pick and is never graded."""
    fixture, model = world()
    _finish_week_one()
    upcoming(fixture)
    compute_projection(model, SEASON, as_of=EARLY, runs=20)
    assert not Pick.objects.exists()
    assert not GradeResult.objects.exists()
    model.refresh_from_db()
    assert not model.is_locked


def test_task_computes_and_ignores_a_missing_model() -> None:
    """The task stores a projection, and a deleted model is a no-op."""
    fixture, model = world()
    _finish_week_one()
    upcoming(fixture)
    project_season.enqueue(model_id=model.pk, season=SEASON)
    assert SeasonProjection.objects.filter(model=model).count() == 1
    project_season.enqueue(model_id=model.pk + 999, season=SEASON)
    assert SeasonProjection.objects.count() == 1
