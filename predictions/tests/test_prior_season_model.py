"""Tests for models that blend in the previous season: frozen setting, no lookahead."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from predictions.models import PredictiveModel
from predictions.services.classify import (
    hash_snapshot,
    make_predictive,
    snapshot_config,
)
from predictions.services.team_scores import score_teams_as_of
from predictions.tests.factories import PredictiveModelFactory
from rankings.models import PriorMode
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 0.0), "Charlie": (300.0, 0.0)}
# Last season the order was reversed, by a wide margin.
LAST_SEASON = {"Alpha": 100.0, "Bravo": 1000.0, "Charlie": 5000.0}
NOW = week_start(2) - timedelta(days=1)


def _world(**config_fields: object) -> tuple[Fixture, PredictiveModel]:
    """Play week 1 and last season's games, then freeze a model of the ranking."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    for field, value in config_fields.items():
        setattr(fixture.config, field, value)
    fixture.config.save()
    add_game(fixture, 1, week_start(1), WEEK_1)
    prior = SeasonFactory.create(year=SEASON - 1)
    for name, yards in LAST_SEASON.items():
        team_season = TeamSeasonFactory.create(
            season=prior, team=fixture.teams[name].team
        )
        game = GameFactory.create(
            season=prior,
            start_date=datetime(2030, 9, 1, tzinfo=UTC),
            home_team_season=team_season,
        )
        for stat, value in ((fixture.points, yards), (fixture.allowed, 1.0)):
            TeamGameStatFactory.create(
                game=game, team_season=team_season, stat_definition=stat, value=value
            )
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    return fixture, model


def test_snapshot_without_the_option_has_no_prior_key() -> None:
    """Existing models keep the snapshot and hash they had."""
    fixture, _ = _world()
    assert "prior" not in snapshot_config(fixture.config)


def test_snapshot_carries_the_setting_and_changes_the_hash() -> None:
    """The frozen recipe names the mode, weight and games, so the hash differs."""
    fixture, plain = _world()
    fixture.config.prior_mode = PriorMode.DECAYING
    fixture.config.prior_weight = Decimal("0.60")
    fixture.config.prior_decay_games = 5
    snapshot = snapshot_config(fixture.config)
    assert snapshot["prior"] == {"mode": "decaying", "weight": "0.6", "decay_games": 5}
    assert hash_snapshot(snapshot) != hash_snapshot(plain.config_snapshot)


def test_classifying_freezes_the_setting() -> None:
    """Editing the ranking afterwards never changes the model (edits fork a version)."""
    fixture, _ = _world(prior_mode=PriorMode.FULL)
    owner = fixture.config.owner
    assert owner is not None
    model = make_predictive(owner, fixture.config)
    frozen = dict(model.config_snapshot)
    assert frozen["prior"]["mode"] == "full"
    fixture.config.prior_mode = PriorMode.OFF
    fixture.config.save()
    model.refresh_from_db()
    assert model.config_snapshot == frozen


def _order(fixture: Fixture, model: PredictiveModel) -> list[str]:
    """Return the model's team names, best score first, at ``NOW``."""
    names = {ts.team_id: name for name, ts in fixture.teams.items()}
    scores = score_teams_as_of(model, SEASON, NOW).scores
    return [names[t] for t in sorted(scores, key=lambda t: -scores[t].composite)]


def test_current_season_alone_follows_week_one() -> None:
    """Without the option the order is week 1's: Alpha, Bravo, Charlie."""
    fixture, model = _world()
    assert _order(fixture, model) == ["Alpha", "Bravo", "Charlie"]


def test_model_scores_blend_last_season() -> None:
    """A full prior flips the order, since last season's order was reversed."""
    fixture, model = _world(prior_mode=PriorMode.FULL)
    assert _order(fixture, model) == ["Charlie", "Bravo", "Alpha"]


def test_no_lookahead_later_games_do_not_change_blended_scores() -> None:
    """Games at or after the cutoff never reach a blended model's scores."""
    fixture, model = _world(prior_mode=PriorMode.FIXED, prior_weight=Decimal("0.50"))
    before = score_teams_as_of(model, SEASON, NOW)
    add_game(fixture, 2, week_start(2), {"Bravo": (9000.0, 0.0)})
    add_game(fixture, 3, week_start(3), {"Charlie": (9000.0, 0.0)})
    after = score_teams_as_of(model, SEASON, NOW)
    assert {k: v.composite for k, v in before.scores.items()} == {
        k: v.composite for k, v in after.scores.items()
    }
