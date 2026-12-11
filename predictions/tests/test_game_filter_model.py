"""Tests for models built on FBS-only / last-N rankings: frozen setting, no lookahead."""

from datetime import timedelta

import pytest

from predictions.models import PredictiveModel
from predictions.services.classify import (
    hash_snapshot,
    make_predictive,
    snapshot_config,
)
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

pytestmark = pytest.mark.django_db

# Alpha's big week 1 is out of a last-1-game window; its week 2 is the worst.
WEEK_1 = {"Alpha": (5000.0, 0.0), "Bravo": (400.0, 0.0), "Charlie": (300.0, 0.0)}
WEEK_2 = {"Alpha": (100.0, 0.0), "Bravo": (400.0, 0.0), "Charlie": (600.0, 0.0)}
NOW = week_start(3) - timedelta(days=1)


def _world(**config_fields: object) -> tuple[Fixture, PredictiveModel]:
    """Play weeks 1 and 2, then freeze a model of the ranking."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    for field, value in config_fields.items():
        setattr(fixture.config, field, value)
    fixture.config.save()
    add_game(fixture, 1, week_start(1), WEEK_1)
    add_game(fixture, 2, week_start(2), WEEK_2)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    return fixture, model


def _order(fixture: Fixture, model: PredictiveModel) -> list[str]:
    """Return the model's team names, best score first, at ``NOW``."""
    names = {ts.team_id: name for name, ts in fixture.teams.items()}
    scores = score_teams_as_of(model, SEASON, NOW).scores
    return [names[t] for t in sorted(scores, key=lambda t: -scores[t].composite)]


def test_snapshot_without_a_filter_has_no_game_filter_key() -> None:
    """Existing models keep the snapshot and hash they had."""
    fixture, _ = _world()
    assert "game_filter" not in snapshot_config(fixture.config)


def test_snapshot_carries_the_filters_and_changes_the_hash() -> None:
    """The frozen recipe names the filters, so the hash differs."""
    fixture, plain = _world()
    fixture.config.fbs_opponents_only = True
    fixture.config.last_n_games = 3
    fixture.config.last_n_reach_back = True
    snapshot = snapshot_config(fixture.config)
    assert snapshot["game_filter"] == {
        "fbs_only": True,
        "last_n": 3,
        "reach_back": True,
    }
    assert hash_snapshot(snapshot) != hash_snapshot(plain.config_snapshot)


def test_classifying_freezes_the_filters() -> None:
    """Editing the ranking afterwards never changes the model."""
    fixture, _ = _world(last_n_games=1)
    owner = fixture.config.owner
    assert owner is not None
    model = make_predictive(owner, fixture.config)
    frozen = dict(model.config_snapshot)
    fixture.config.last_n_games = None
    fixture.config.save()
    model.refresh_from_db()
    assert model.config_snapshot == frozen


def test_all_games_count_by_default() -> None:
    """Without the filter Alpha's big week 1 wins."""
    fixture, model = _world()
    assert _order(fixture, model) == ["Alpha", "Charlie", "Bravo"]


def test_last_game_only_with_the_filter() -> None:
    """With last-1 only week 2 counts, so Alpha is last."""
    fixture, model = _world(last_n_games=1)
    assert _order(fixture, model) == ["Charlie", "Bravo", "Alpha"]


def test_no_lookahead_later_games_do_not_change_window_scores() -> None:
    """Games at or after the cutoff never reach a last-N model's scores."""
    fixture, model = _world(last_n_games=1, last_n_reach_back=True)
    before = score_teams_as_of(model, SEASON, NOW)
    add_game(fixture, 3, week_start(3), {"Bravo": (9000.0, 0.0)})  # at the cutoff
    add_game(fixture, 4, week_start(4), {"Charlie": (9000.0, 0.0)})
    after = score_teams_as_of(model, SEASON, NOW + timedelta(days=2))
    again = score_teams_as_of(model, SEASON, NOW)
    assert {k: v.composite for k, v in before.scores.items()} == {
        k: v.composite for k, v in again.scores.items()
    }
    assert after.scores != before.scores  # the later cutoff does see week 3
