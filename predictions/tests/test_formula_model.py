"""Tests for formula rankings made predictive: frozen recipe, margins, no lookahead."""

from datetime import timedelta
from math import sqrt

import pytest
from django.core.exceptions import PermissionDenied

from accounts.tests.factories import UserFactory
from predictions.models import Pick, PickStatus, PredictiveModel
from predictions.services.classify import (
    hash_snapshot,
    make_predictive,
    snapshot_config,
)
from predictions.services.picks import generate_picks
from predictions.services.team_scores import score_teams_as_of
from predictions.tests.factories import PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db

FORMULA = "total_yards - 100 * turnovers_lost"
WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
NOW = week_start(2) - timedelta(days=1)


def _world(formula: str = FORMULA) -> tuple[Fixture, PredictiveModel]:
    """Play week 1 and make a model from a formula ranking over box-score stats."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    fixture.config.components.all().delete()
    fixture.config.formula = formula
    fixture.config.save()
    add_game(fixture, 1, week_start(1), WEEK_1)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    return fixture, model


def _upcoming(fixture: Fixture, home: str, away: str) -> Game:
    """Schedule a week 2 game between two of the fixture's teams."""
    return GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=fixture.teams[home],
        away_team_season=fixture.teams[away],
    )


def test_snapshot_carries_the_canonical_formula() -> None:
    """The recipe stores the formula text in canonical form and z-score normalization."""
    fixture, _ = _world()
    snapshot = snapshot_config(fixture.config)
    assert snapshot["formula"] == ("(team.total_yards - (100.0 * team.turnovers_lost))")
    assert snapshot["components"] == []
    assert snapshot["normalization"] == "zscore"


def test_weighted_snapshot_has_no_formula_key() -> None:
    """Weighted rankings keep the snapshot (and hash) they always had."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    assert "formula" not in snapshot_config(fixture.config)


def test_spelling_does_not_change_the_snapshot_hash() -> None:
    """Spacing and short names give the same frozen recipe."""
    fixture, _ = _world()
    first = hash_snapshot(snapshot_config(fixture.config))
    fixture.config.formula = "team.total_yards-100*team.turnovers_lost"
    assert hash_snapshot(snapshot_config(fixture.config)) == first


def test_owner_can_make_a_formula_ranking_predictive() -> None:
    """Classifying copies the formula; editing the ranking later never changes the model."""
    fixture, _ = _world()
    owner = fixture.config.owner
    assert owner is not None
    model = make_predictive(owner, fixture.config)
    frozen = dict(model.config_snapshot)
    assert frozen["formula"].startswith("(team.total_yards")
    fixture.config.formula = "total_yards"
    fixture.config.save()
    model.refresh_from_db()
    assert model.config_snapshot == frozen


def test_only_the_owner_may_classify() -> None:
    """Another member is refused, as for any ranking."""
    fixture, _ = _world()
    with pytest.raises(PermissionDenied):
        make_predictive(UserFactory.create(), fixture.config)


def test_scores_are_z_scores_of_the_formula_value() -> None:
    """Values 500, 300, 100 standardize to +/- sqrt(1.5) and 0."""
    fixture, model = _world()
    scores = score_teams_as_of(model, SEASON, NOW)
    by_name = {name: scores.scores[ts.team_id] for name, ts in fixture.teams.items()}
    assert by_name["Alpha"].composite == pytest.approx(sqrt(1.5))
    assert by_name["Bravo"].composite == pytest.approx(0.0)
    assert by_name["Charlie"].composite == pytest.approx(-sqrt(1.5))
    assert by_name["Alpha"].contributions == {"formula_value": 500.0}
    assert scores.unavailable == ()


def test_no_lookahead_later_games_do_not_change_scores() -> None:
    """Games at or after the cutoff never reach a formula model's scores or picks."""
    fixture, model = _world()
    game = _upcoming(fixture, "Alpha", "Bravo")
    before = score_teams_as_of(model, SEASON, NOW)
    add_game(fixture, 2, week_start(2), {"Bravo": (9000.0, 0.0)})
    add_game(fixture, 3, week_start(3), {"Charlie": (9000.0, 0.0)})
    after = score_teams_as_of(model, SEASON, NOW)
    assert {k: v.composite for k, v in before.scores.items()} == {
        k: v.composite for k, v in after.scores.items()
    }
    generate_picks(model, now=NOW)
    pick = Pick.objects.get(model=model, game=game)
    assert pick.status == PickStatus.PICK
    assert pick.home_snapshot.score == pytest.approx(sqrt(1.5))
    assert pick.home_snapshot.components["contributions"] == {"formula_value": 500.0}
    assert pick.home_snapshot.cutoff == NOW


def test_formula_with_a_stat_that_has_no_box_score_source_scores_nothing() -> None:
    """The model lists the unavailable stats and makes no picks rather than guess."""
    fixture = build_ranking()  # pts_test and allowed_test are not box-score stats
    fixture.config.components.all().delete()
    fixture.config.formula = "pts_test - allowed_test"
    fixture.config.save()
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    add_game(fixture, 1, week_start(1), {"Alpha": (1.0, 1.0)})
    scores = score_teams_as_of(model, SEASON, NOW)
    assert scores.scores == {}
    assert set(scores.unavailable) == {"team.pts_test", "team.allowed_test"}
