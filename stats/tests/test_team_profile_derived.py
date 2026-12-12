"""Regression tests: yards allowed and yards per play on the team page (#570)."""

from datetime import UTC, datetime

import pytest

from stats.models import StatDefinition, TeamSeason
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.team_profile_page import build_team_profile
from stats.tests.factories import (
    GameFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _game_stat(game: object, team: TeamSeason, key: str, value: float) -> None:
    """Store one box-score value for ``team`` in ``game``."""
    TeamGameStatFactory.create(
        game=game,
        team_season=team,
        stat_definition=StatDefinition.objects.get(key=key),
        value=value,
    )


def test_bars_show_real_yards_allowed_and_yards_per_play() -> None:
    """The season bars read the stored season totals."""
    seed_stat_definitions()
    team = TeamSeasonFactory.create()
    for key, value in {
        "team.games": 10,
        "team.total_yards": 4000,
        "team.off_plays": 800,
        "team.total_yards_allowed": 3000,
        "team.def_plays": 750,
    }.items():
        TeamSeasonStatFactory.create(
            team_season=team,
            stat_definition=StatDefinition.objects.get(key=key),
            value=value,
        )
    bars = {b.key: b.value for b in build_team_profile(team.team_id, {}).bars}
    assert bars["team.total_yards_allowed_per_game"] == "300.0"
    assert bars["team.yards_per_play"] == "5.00"


@pytest.mark.parametrize(
    ("stat", "expected"),
    [
        # Opponent gained 250 yards; the team allowed them in that game.
        ("team.total_yards_allowed_per_game", "250.0"),
        # 400 yards over 30 rushes + 30 passes.
        ("team.yards_per_play", "6.67"),
        # Opponent: 250 yards over 20 rushes + 30 passes.
        ("team.yards_per_play_allowed", "5.00"),
    ],
)
def test_game_values_use_the_opponents_box_score(stat: str, expected: str) -> None:
    """Trend and split values for allowed and per-play stats are not blank."""
    seed_stat_definitions()
    team = TeamSeasonFactory.create()
    other = TeamSeasonFactory.create(season=team.season)
    game = GameFactory.create(
        season=team.season,
        home_team_season=team,
        away_team_season=other,
        completed=True,
        home_points=30,
        away_points=10,
        start_date=datetime(2025, 9, 1, tzinfo=UTC),
    )
    for side, yards, rushes, passes in ((team, 400, 30, 30), (other, 250, 20, 30)):
        _game_stat(game, side, "team.total_yards", yards)
        _game_stat(game, side, "team.rushing_attempts", rushes)
        _game_stat(game, side, "team.pass_attempts", passes)
    profile = build_team_profile(team.team_id, {"stat": stat})
    assert profile.trend is not None
    assert [c.value for c in profile.trend.table.rows[0]][1] == expected
    if stat == "team.total_yards_allowed_per_game":
        # The venue split lists this stat too.
        venue = profile.splits[0].table.rows[0]
        assert expected in [c.value for c in venue]
