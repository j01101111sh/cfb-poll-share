"""Tests for reading ratings: ranking by value and the no-lookahead rule."""

from datetime import UTC, datetime, timedelta

import pytest

from stats.models import RatingSystem, SeasonType
from stats.services.ratings import rank_by_value, release_at_week, release_before
from stats.tests.factories import SeasonFactory, TeamRatingFactory, TeamSeasonFactory

pytestmark = pytest.mark.django_db

LOCK = datetime(2025, 9, 6, 16, 0, tzinfo=UTC)


def test_rank_by_value_orders_high_to_low_with_shared_ties() -> None:
    """The highest value is rank 1 and a tie shares a rank, skipping the next."""
    entries = rank_by_value({1: 5.0, 2: 9.0, 3: 5.0, 4: -1.0})
    assert {k: e.rank for k, e in entries.items()} == {2: 1, 1: 2, 3: 2, 4: 4}


def test_release_at_week_takes_the_latest_snapshot_up_to_the_week() -> None:
    """A later week or postseason snapshot is ignored for an earlier week."""
    season = SeasonFactory.create(year=2025)
    team = TeamSeasonFactory.create(season=season)
    for kind, week, value in (
        (SeasonType.REGULAR, 1, 1.0),
        (SeasonType.REGULAR, 3, 3.0),
        (SeasonType.POSTSEASON, 1, 9.0),
    ):
        TeamRatingFactory.create(
            season=season, team_season=team, season_type=kind, week=week, value=value
        )
    snapshot = release_at_week(2025, RatingSystem.SP, SeasonType.REGULAR, 5)
    assert snapshot is not None
    assert (snapshot.week, snapshot.entries[team.pk].value) == (3, 3.0)
    late = release_at_week(2025, RatingSystem.SP, SeasonType.POSTSEASON, 1)
    assert late is not None
    assert late.entries[team.pk].value == 9.0
    assert release_at_week(2025, RatingSystem.FPI, SeasonType.REGULAR, 5) is None
    assert release_at_week(2025, RatingSystem.SP, SeasonType.REGULAR, 0) is None


def test_no_lookahead_only_snapshots_available_before_the_lock() -> None:
    """A snapshot stored at or after the lock never reaches a pick (model-integrity)."""
    season = SeasonFactory.create(year=2025)
    team = TeamSeasonFactory.create(season=season)
    TeamRatingFactory.create(
        season=season,
        team_season=team,
        week=1,
        value=1.0,
        available_from=LOCK - timedelta(days=7),
    )
    TeamRatingFactory.create(
        season=season,
        team_season=team,
        week=2,
        value=2.0,
        available_from=LOCK - timedelta(seconds=1),
    )
    # Stored exactly at the lock and after it: both are lookahead.
    TeamRatingFactory.create(
        season=season, team_season=team, week=3, value=3.0, available_from=LOCK
    )
    TeamRatingFactory.create(
        season=season,
        team_season=team,
        week=4,
        value=4.0,
        available_from=LOCK + timedelta(days=1),
    )
    snapshot = release_before(2025, RatingSystem.SP, LOCK)
    assert snapshot is not None
    assert (snapshot.week, snapshot.entries[team.pk].value) == (2, 2.0)
    assert release_before(2025, RatingSystem.SP, LOCK - timedelta(days=30)) is None


def test_a_backfilled_snapshot_never_counts_for_a_past_lock() -> None:
    """Rows stored now for an old season are unavailable to its old picks."""
    season = SeasonFactory.create(year=2019)
    TeamRatingFactory.create(season=season)  # available_from defaults to now
    assert (
        release_before(2019, RatingSystem.SP, datetime(2019, 9, 1, tzinfo=UTC)) is None
    )
