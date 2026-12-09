"""Tests for multi-step rankings made predictive: frozen graph, margins, no lookahead."""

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
from rankings.models import Mode, RankingStage, StagePass
from rankings.services.stage_builder import (
    StageRow,
    TermRow,
    build_specs,
    save_stage_ranking,
)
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

YARDS, TURNOVERS = GAME_LEVEL_KEYS
# Alpha is best at both, Charlie worst: 500/0, 400/1, 300/2 yards and turnovers.
WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
NOW = week_start(2) - timedelta(days=1)


def _world() -> tuple[Fixture, PredictiveModel]:
    """Play week 1 and make a model from an offense, defense and combining stage."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS, mode=Mode.STAGED)
    fixture.config.components.all().delete()
    rows = [
        StageRow("stats", "Offense", terms=[TermRow(YARDS, "1")]),
        StageRow("stats", "Care", terms=[TermRow(TURNOVERS, "1")]),
        StageRow("combine", "Overall", terms=[TermRow("0", "1"), TermRow("1", "1")]),
    ]
    assert build_specs(rows)[1] == []
    owner = fixture.config.owner
    assert owner is not None
    save_stage_ranking(fixture.config, owner, rows)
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


def test_snapshot_carries_the_whole_graph_by_value() -> None:
    """The recipe holds every stage, its terms and the pass mode."""
    fixture, _ = _world()
    snapshot = snapshot_config(fixture.config)
    assert snapshot["mode"] == "staged"
    assert snapshot["stage_pass"] == "score"
    assert snapshot["normalization"] == "zscore"
    assert snapshot["stage_normalization"] == "zscore"
    assert [s["name"] for s in snapshot["stages"]] == ["Offense", "Care", "Overall"]
    assert snapshot["stages"][1]["terms"][0]["higher_is_better"] is False
    assert [t["input"] for t in snapshot["stages"][2]["terms"]] == [0, 1]


def test_weighted_snapshot_has_no_stage_keys() -> None:
    """Other rankings keep the snapshot (and hash) they always had."""
    snapshot = snapshot_config(build_ranking(keys=GAME_LEVEL_KEYS).config)
    assert "stages" not in snapshot
    assert "stage_pass" not in snapshot


def test_owner_can_classify_and_editing_never_changes_the_model() -> None:
    """A locked model keeps its graph however the ranking changes afterwards."""
    fixture, _ = _world()
    owner = fixture.config.owner
    assert owner is not None
    model = make_predictive(owner, fixture.config)
    frozen = dict(model.config_snapshot)
    RankingStage.objects.filter(config=fixture.config).update(name="Renamed")
    fixture.config.stage_pass = StagePass.RANK
    fixture.config.save()
    model.refresh_from_db()
    assert model.config_snapshot == frozen
    assert hash_snapshot(snapshot_config(fixture.config)) != model.config_hash


def test_only_the_owner_may_classify() -> None:
    """Another member is refused, as for any ranking."""
    fixture, _ = _world()
    with pytest.raises(PermissionDenied):
        make_predictive(UserFactory.create(), fixture.config)


def test_an_empty_graph_cannot_be_classified() -> None:
    """A multi-step ranking with no stages has nothing to grade."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS, mode=Mode.STAGED)
    fixture.config.components.all().delete()
    owner = fixture.config.owner
    assert owner is not None
    with pytest.raises(Exception, match="at least one"):
        make_predictive(owner, fixture.config)


def test_scores_are_standardized_stage_scores() -> None:
    """Each stage is a z-score, their mean is the composite, standardized again."""
    fixture, model = _world()
    scores = score_teams_as_of(model, SEASON, NOW)
    by_name = {name: scores.scores[ts.team_id] for name, ts in fixture.teams.items()}
    # Both stages order the teams the same way, so the final is 1.22, 0, -1.22 standardized.
    assert by_name["Alpha"].composite == pytest.approx(sqrt(1.5))
    assert by_name["Bravo"].composite == pytest.approx(0.0)
    assert by_name["Charlie"].composite == pytest.approx(-sqrt(1.5))
    assert scores.unavailable == ()


def test_no_lookahead_later_games_do_not_change_scores() -> None:
    """Games at or after the cutoff never reach a multi-step model's scores or picks."""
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
    assert pick.home_snapshot.cutoff == NOW


def test_a_stat_with_no_box_score_source_scores_nothing() -> None:
    """The model lists the unavailable stats and makes no picks rather than guess."""
    fixture = build_ranking(mode=Mode.STAGED)  # pts_test / allowed_test: no box score
    fixture.config.components.all().delete()
    rows = [
        StageRow("stats", "Offense", terms=[TermRow("team.pts_test", "1")]),
        StageRow("stats", "Defense", terms=[TermRow("team.allowed_test", "1")]),
        StageRow("combine", "Overall", terms=[TermRow("0", "1"), TermRow("1", "1")]),
    ]
    build_specs(rows)
    owner = fixture.config.owner
    assert owner is not None
    save_stage_ranking(fixture.config, owner, rows)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    add_game(fixture, 1, week_start(1), {"Alpha": (1.0, 1.0)})
    scores = score_teams_as_of(model, SEASON, NOW)
    assert scores.scores == {}
    assert set(scores.unavailable) == {"team.pts_test", "team.allowed_test"}
