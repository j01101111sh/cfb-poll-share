"""Tests for the Vegas and poll baselines (E9-04)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from predictions.services.baselines import (
    Baseline,
    GradedGame,
    PollTiming,
    baseline_pick,
    compare_to_baseline,
    grade_against_baselines,
    latest_poll_before_kickoff,
    poll_baseline_pick,
    vegas_baseline_pick,
)
from predictions.services.metrics import GradedPick
from stats.models import Game, PollType, SeasonType
from stats.tests.factories.betting_line import BettingLineFactory
from stats.tests.factories.game import GameFactory
from stats.tests.factories.poll import PollFactory
from stats.tests.factories.poll_entry import PollEntryFactory

KICKOFF = datetime(2025, 9, 6, 19, 30, tzinfo=UTC)
LOCK = KICKOFF - timedelta(hours=2)
BEFORE = KICKOFF - timedelta(days=2)
AFTER = KICKOFF + timedelta(hours=1)

pytestmark = pytest.mark.django_db


def _game(week: int = 2, **kwargs: object) -> Game:
    """Create a game kicking off at ``KICKOFF``."""
    return GameFactory.create(start_date=KICKOFF, week=week, **kwargs)


def _rank(
    game: Game,
    poll_type: PollType,
    week: int,
    home: int | None,
    away: int | None,
    seen: datetime = BEFORE,
    season_type: str = SeasonType.REGULAR,
) -> None:
    """Create a poll with the given ranks (None means unranked) for a game's teams."""
    poll = PollFactory.create(
        season=game.season,
        poll_type=poll_type,
        week=week,
        season_type=season_type,
        first_seen_at=seen,
        available_from=seen,
    )
    for team_season, rank in (
        (game.home_team_season, home),
        (game.away_team_season, away),
    ):
        if rank is not None:
            PollEntryFactory.create(poll=poll, team_season=team_season, rank=rank)


def test_vegas_home_favorite() -> None:
    """A negative spread makes the home team the baseline pick."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("-3.5"), fetched_at=BEFORE)
    assert vegas_baseline_pick(game, LOCK) is True


def test_vegas_away_favorite() -> None:
    """A positive spread makes the away team the baseline pick."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("3.5"), fetched_at=BEFORE)
    assert vegas_baseline_pick(game, LOCK) is False


def test_vegas_pickem_and_missing_line_are_no_pick() -> None:
    """Spread 0 and no line at all both mean no baseline pick."""
    pickem = _game()
    BettingLineFactory.create(game=pickem, spread=Decimal("0"), fetched_at=BEFORE)
    assert vegas_baseline_pick(pickem, LOCK) is None
    assert vegas_baseline_pick(_game(), LOCK) is None


def test_vegas_ignores_lines_after_lock() -> None:
    """A line fetched after lock time is never used."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("-3"), fetched_at=BEFORE)
    BettingLineFactory.create(
        game=game, spread=Decimal("6"), fetched_at=LOCK + timedelta(minutes=1)
    )
    assert vegas_baseline_pick(game, LOCK) is True


def test_poll_higher_rank_wins() -> None:
    """The better-ranked team is the pick."""
    game = _game()
    _rank(game, PollType.AP, 2, home=10, away=4)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is False


def test_poll_ranked_beats_unranked() -> None:
    """A ranked team beats an unranked one, on either side."""
    game = _game()
    _rank(game, PollType.AP, 2, home=None, away=25)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is False
    other = _game()
    _rank(other, PollType.AP, 2, home=25, away=None)
    assert poll_baseline_pick(other, PollType.AP, LOCK) is True


def test_poll_two_unranked_is_no_pick() -> None:
    """Two unranked teams give no pick."""
    game = _game()
    _rank(game, PollType.AP, 2, home=None, away=None)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is None


def test_poll_released_after_kickoff_is_never_used() -> None:
    """A poll first seen after kickoff is ignored, even if as_of is later."""
    game = _game()
    _rank(game, PollType.AP, 2, home=1, away=None, seen=AFTER)
    assert (
        latest_poll_before_kickoff(game, PollType.AP, AFTER + timedelta(days=9)) is None
    )
    assert poll_baseline_pick(game, PollType.AP, AFTER) is None


def test_poll_falls_back_to_earlier_known_poll() -> None:
    """A late poll is skipped in favor of the latest earlier one."""
    game = _game()
    _rank(game, PollType.AP, 1, home=20, away=None, seen=BEFORE - timedelta(days=7))
    _rank(game, PollType.AP, 2, home=None, away=3, seen=AFTER)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is True


def test_poll_for_later_week_is_never_used() -> None:
    """A poll for a later week than the game is excluded even if known early."""
    game = _game(week=2)
    _rank(game, PollType.AP, 3, home=None, away=5, seen=BEFORE)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is None


def test_poll_latest_week_wins() -> None:
    """The newest eligible week decides."""
    game = _game(week=3)
    _rank(game, PollType.AP, 1, home=1, away=2, seen=BEFORE - timedelta(days=14))
    _rank(game, PollType.AP, 3, home=9, away=2, seen=BEFORE)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is False


def test_postseason_game_may_use_regular_season_poll() -> None:
    """Regular-season polls rank before a postseason game's week."""
    game = _game(week=1, season_type=SeasonType.POSTSEASON)
    _rank(game, PollType.AP, 15, home=None, away=8, season_type=SeasonType.REGULAR)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is False


def test_cfp_requires_a_ranking_in_the_games_own_week() -> None:
    """CFP does not carry an earlier week's ranking forward."""
    game = _game(week=12)
    _rank(game, PollType.CFP, 11, home=2, away=None)
    assert poll_baseline_pick(game, PollType.CFP, LOCK) is None
    _rank(game, PollType.CFP, 12, home=2, away=None)
    assert poll_baseline_pick(game, PollType.CFP, LOCK) is True


def test_backfill_uses_available_from_not_first_seen() -> None:
    """Backfilled polls are timed by available_from."""
    game = _game()
    poll = PollFactory.create(
        season=game.season,
        week=2,
        poll_type=PollType.AP,
        first_seen_at=AFTER + timedelta(days=300),
        available_from=BEFORE,
    )
    PollEntryFactory.create(poll=poll, team_season=game.home_team_season, rank=1)
    assert poll_baseline_pick(game, PollType.AP, LOCK, PollTiming.LIVE) is None
    assert poll_baseline_pick(game, PollType.AP, LOCK, PollTiming.BACKFILL) is True


def test_backfill_with_no_available_from_is_no_pick() -> None:
    """A poll with no available_from cannot be placed in time."""
    game = _game()
    poll = PollFactory.create(
        season=game.season,
        week=2,
        poll_type=PollType.AP,
        first_seen_at=BEFORE,
        available_from=None,
    )
    PollEntryFactory.create(poll=poll, team_season=game.home_team_season, rank=1)
    assert poll_baseline_pick(game, PollType.AP, LOCK, PollTiming.BACKFILL) is None


def test_game_without_kickoff_has_no_poll_pick() -> None:
    """Without a kickoff the cut-off is unknown, so there is no pick."""
    game = GameFactory.create(start_date=None, week=2)
    _rank(game, PollType.AP, 2, home=1, away=None)
    assert poll_baseline_pick(game, PollType.AP, LOCK) is None


def _pick(pick_home: bool, margin: float) -> GradedPick:
    """Build a graded pick."""
    return GradedPick(pick_home=pick_home, actual_home_margin=margin)


def test_compare_uses_matched_subset_and_reports_n() -> None:
    """Games with no baseline pick are excluded from both sides."""
    result = compare_to_baseline(
        Baseline.AP,
        [
            (_pick(True, 7), True),  # both right
            (_pick(True, -3), False),  # baseline right, model wrong
            (_pick(True, 10), False),  # model right, baseline wrong
            (_pick(False, 10), None),  # unmatched: dropped
        ],
    )
    assert result.n == 3
    assert result.model_accuracy.n == 3
    assert result.model_accuracy.value == pytest.approx(2 / 3)
    assert result.baseline_accuracy.value == pytest.approx(2 / 3)
    assert (result.model_vs_baseline.wins, result.model_vs_baseline.losses) == (1, 1)


def test_compare_empty_has_no_value() -> None:
    """With no matched games the values are None, not zero."""
    result = compare_to_baseline(Baseline.VEGAS, [(_pick(True, 3), None)])
    assert result.n == 0
    assert result.model_accuracy.value is None
    assert result.baseline_accuracy.value is None


def test_grade_against_baselines_end_to_end() -> None:
    """Each baseline gets its own matched n."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("-3"), fetched_at=BEFORE)
    _rank(game, PollType.AP, 2, home=None, away=4)
    graded = [GradedGame(game=game, pick=_pick(True, 3), lock_at=LOCK)]
    results = grade_against_baselines(graded)
    assert results[Baseline.VEGAS].n == 1
    assert results[Baseline.AP].n == 1
    assert results[Baseline.AP].model_vs_baseline.wins == 1
    assert results[Baseline.CFP].n == 0


def test_baseline_pick_dispatch() -> None:
    """baseline_pick routes to the right rule."""
    game = _game()
    BettingLineFactory.create(game=game, spread=Decimal("2"), fetched_at=BEFORE)
    assert baseline_pick(Baseline.VEGAS, game, LOCK) is False
    assert baseline_pick(Baseline.CFP, game, LOCK) is None
