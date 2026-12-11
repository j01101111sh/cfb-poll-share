"""Tests for in-season recency weighting (docs/recency-weighting.md)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from accounts.tests.factories import UserFactory
from rankings.models import PriorMode
from rankings.services.as_of import build_as_of_matrix
from rankings.services.compute import compute_ranking
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2032
YARDS = "team.total_yards"
PER_GAME = "team.total_yards_per_game"
START = datetime(2032, 8, 30, 19, 30, tzinfo=UTC)


class World:
    """One team with a per-game yards ranking, and a helper to play games."""

    def __init__(self, **config_fields: object) -> None:
        """Create the season, config, stats and team."""
        self.season = SeasonFactory.create(year=SEASON)
        self.config = RankingConfigFactory.create(season=self.season, **config_fields)
        self.yards = StatDefinitionFactory.create(key=YARDS, label="Yards")
        per_game = StatDefinitionFactory.create(key=PER_GAME, label="Yards/game")
        RankingComponentFactory.create(
            config=self.config, stat=per_game, weight=Decimal(1)
        )
        self.team_season = TeamSeasonFactory.create(
            season=self.season, team=TeamFactory.create(school="Alpha")
        )
        self.team_id = self.team_season.team_id

    def play(
        self, week: int, yards: float, kickoff: datetime | None = None
    ) -> datetime:
        """Play a game ``week`` weeks after the start (or at ``kickoff``)."""
        kickoff = kickoff or START + timedelta(weeks=week)
        game = GameFactory.create(
            season_id=SEASON,
            week=week + 1,
            start_date=kickoff,
            home_team_season=self.team_season,
            away_team_season=TeamSeasonFactory.create(season_id=SEASON),
        )
        TeamGameStatFactory.create(
            game=game,
            team_season=self.team_season,
            stat_definition=self.yards,
            value=yards,
        )
        return kickoff

    def per_game_yards(self, cutoff: datetime) -> float | None:
        """Return the team's yards per game as of ``cutoff``."""
        matrix, _games = build_as_of_matrix(self.config, SEASON, [PER_GAME], cutoff)
        return matrix[self.team_id][PER_GAME]


def test_without_the_option_every_game_counts_equally() -> None:
    """A plain ranking averages games with equal weight."""
    world = World()
    world.play(0, 100)
    world.play(4, 300)
    assert world.per_game_yards(START + timedelta(weeks=4, hours=1)) == pytest.approx(
        200.0
    )


def test_recent_games_count_more() -> None:
    """With a 4-week half-life, a game 4 weeks older counts half as much."""
    world = World(recency_half_life_weeks=4)
    world.play(0, 100)
    kickoff = world.play(4, 300)
    # Weights 0.5 (4 weeks + a few seconds old) and 1 (cutoff right after).
    cutoff = kickoff + timedelta(seconds=1)
    assert world.per_game_yards(cutoff) == pytest.approx(
        (0.5 * 100 + 1.0 * 300) / 1.5, rel=1e-3
    )


def test_weights_are_relative_to_the_cutoff() -> None:
    """A later cutoff ages every game, so older games lose weight."""
    world = World(recency_half_life_weeks=2)
    world.play(0, 100)
    world.play(1, 300)
    soon = world.per_game_yards(START + timedelta(weeks=1, seconds=1))
    later = world.per_game_yards(START + timedelta(weeks=9))
    assert soon is not None
    assert later is not None
    # Both ages grow by 8 weeks, so the ratio of weights stays 2 ** -0.5.
    assert soon == pytest.approx(later, rel=1e-3)
    # Equal weights would give 200; the newer, higher game pulls it up.
    assert soon > 200


def test_no_lookahead_game_after_cutoff_changes_nothing() -> None:
    """Games at or after the cutoff change neither the stats nor the weights."""
    world = World(recency_half_life_weeks=3)
    world.play(0, 100)
    world.play(2, 200)
    cutoff = START + timedelta(weeks=3)
    before = world.per_game_yards(cutoff)
    world.play(3, 9999)  # kicks off at the cutoff
    world.play(6, 9999)
    assert world.per_game_yards(cutoff) == before


def test_prior_blend_decay_counts_real_games() -> None:
    """A fading prior weight follows games played, not recency-weighted games."""
    world = World(
        recency_half_life_weeks=1,
        prior_mode=PriorMode.DECAYING,
        prior_weight=Decimal("1.00"),
        prior_decay_games=2,
    )
    prior = SeasonFactory.create(year=SEASON - 1)
    prior_team = TeamSeasonFactory.create(season=prior, team_id=world.team_id)
    game = GameFactory.create(
        season_id=SEASON - 1,
        start_date=datetime(2031, 9, 1, tzinfo=UTC),
        home_team_season=prior_team,
        away_team_season=TeamSeasonFactory.create(season_id=SEASON - 1),
    )
    TeamGameStatFactory.create(
        game=game, team_season=prior_team, stat_definition=world.yards, value=1000
    )
    world.play(0, 100)
    kickoff = world.play(5, 100)
    # Two games played: the prior weight has faded to 0, whatever the recency
    # weights are, so only this season's 100 yards per game remain.
    assert world.per_game_yards(kickoff + timedelta(seconds=1)) == pytest.approx(100.0)


def test_hash_changes_only_when_the_option_is_set() -> None:
    """The half-life is part of the hash; leaving it blank keeps the old hash."""
    world = World()
    plain = compute_config_hash(world.config)
    world.config.recency_half_life_weeks = 4
    four = compute_config_hash(world.config)
    world.config.recency_half_life_weeks = 5
    assert len({plain, four, compute_config_hash(world.config)}) == 3
    world.config.recency_half_life_weeks = None
    assert compute_config_hash(world.config) == plain


def test_fork_copies_the_half_life() -> None:
    """A fork keeps the option, and so the hash."""
    world = World(recency_half_life_weeks=6)
    world.config.refresh_from_db()
    fork = fork_ranking(UserFactory.create(), world.config)
    assert fork.recency_half_life_weeks == 6
    assert fork.config_hash == world.config.config_hash


def test_half_life_is_validated() -> None:
    """A half-life of zero or more than 20 weeks is rejected."""
    world = World()
    for bad in (0, 21):
        world.config.recency_half_life_weeks = bad
        with pytest.raises(ValidationError):
            world.config.full_clean()


def test_season_to_date_counts_from_the_latest_kickoff() -> None:
    """With no cutoff the newest game has full weight, so the page matches an as-of run."""
    world = World(recency_half_life_weeks=4)
    world.play(0, 100)
    kickoff = world.play(4, 300)
    matrix, _games = build_as_of_matrix(world.config, SEASON, [PER_GAME], None)
    assert matrix[world.team_id][PER_GAME] == pytest.approx(
        (0.5 * 100 + 1.0 * 300) / 1.5
    )
    assert kickoff > START


def test_season_to_date_ranking_uses_game_weights() -> None:
    """The season-to-date ranking reads box scores, not the stored season totals."""
    world = World(recency_half_life_weeks=1)
    world.play(0, 100)
    world.play(2, 300)
    scores = compute_ranking(world.config, use_cache=False).result.scores
    assert [s.team_id for s in scores] == [world.team_id]


def test_recency_weights_the_last_n_window() -> None:
    """Recency applies inside a last-N window: older games in it count less."""
    world = World(recency_half_life_weeks=4, last_n_games=2)
    world.play(0, 9999)  # outside the window of two
    world.play(1, 100)
    kickoff = world.play(5, 300)
    cutoff = kickoff + timedelta(seconds=1)
    assert world.per_game_yards(cutoff) == pytest.approx(
        (0.5 * 100 + 1.0 * 300) / 1.5, rel=1e-3
    )


def test_no_lookahead_with_last_n_and_recency() -> None:
    """Later games change neither the window nor the weights."""
    world = World(recency_half_life_weeks=2, last_n_games=2)
    world.play(0, 100)
    world.play(1, 200)
    cutoff = START + timedelta(weeks=3)
    before = world.per_game_yards(cutoff)
    world.play(3, 9999)
    world.play(6, 9999)
    assert world.per_game_yards(cutoff) == before
