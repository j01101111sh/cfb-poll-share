"""Tests for reading lines: as-of queries, favorite and consensus, no lookahead."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from stats.models import Game
from stats.services.betting_lines import (
    ConsensusSource,
    Favorite,
    consensus_line,
    favorite_for,
    lines_as_of,
)
from stats.tests.factories import BettingLineFactory, GameFactory

pytestmark = pytest.mark.django_db

T0 = datetime(2025, 8, 26, 12, tzinfo=UTC)
LOCK = datetime(2025, 8, 30, 19, 30, tzinfo=UTC)


def _line(
    game: Game,
    provider: str,
    spread: str | None,
    *,
    at: datetime = T0,
    total: str | None = None,
) -> None:
    """Store one line."""
    BettingLineFactory.create(
        game=game,
        provider=provider,
        fetched_at=at,
        spread=Decimal(spread) if spread is not None else None,
        spread_open=None,
        total=Decimal(total) if total is not None else None,
        total_open=None,
    )


@pytest.mark.parametrize(
    ("spread", "expected"),
    [
        ("-7", Favorite.HOME),
        ("-0.5", Favorite.HOME),
        ("7", Favorite.AWAY),
        ("0.5", Favorite.AWAY),
        ("0", None),
        ("0.00", None),
        (None, None),
    ],
)
def test_favorite_for(spread: str | None, expected: Favorite | None) -> None:
    """Negative favors home, positive favors away, and 0 has no favorite."""
    assert favorite_for(Decimal(spread) if spread is not None else None) is expected


def test_provider_consensus_wins_over_median() -> None:
    """A row from the ``consensus`` provider is used as is."""
    game = GameFactory.create()
    _line(game, "consensus", "-7")
    _line(game, "Book A", "-10")
    _line(game, "Book B", "-12")
    line = consensus_line(game, LOCK)
    assert line is not None
    assert line.source is ConsensusSource.PROVIDER
    assert line.spread == Decimal("-7")
    assert line.favorite is Favorite.HOME


def test_median_of_odd_and_even_provider_counts() -> None:
    """Without a consensus row the median is used, averaging for an even count."""
    game = GameFactory.create()
    for provider, spread in (("A", "-3"), ("B", "-7"), ("C", "-4")):
        _line(game, provider, spread)
    odd = consensus_line(game, LOCK)
    assert odd is not None
    assert odd.source is ConsensusSource.MEDIAN
    assert odd.spread == Decimal("-4")
    assert odd.providers == 3

    _line(game, "D", "-6")
    even = consensus_line(game, LOCK)
    assert even is not None
    assert even.spread == Decimal("-5")


def test_median_ignores_providers_without_a_value() -> None:
    """A provider with no spread still counts for the total, not the spread."""
    game = GameFactory.create()
    _line(game, "A", "-3", total="50")
    _line(game, "B", None, total="54")
    line = consensus_line(game, LOCK)
    assert line is not None
    assert line.spread == Decimal("-3")
    assert line.total == Decimal("52")


def test_pickem_median_has_no_favorite() -> None:
    """A median of 0 has no favorite."""
    game = GameFactory.create()
    _line(game, "A", "-1")
    _line(game, "B", "1")
    line = consensus_line(game, LOCK)
    assert line is not None
    assert line.spread == 0
    assert line.favorite is None


def test_no_lookahead_for_lines_fetched_after_the_lock() -> None:
    """A line fetched after ``as_of`` never reaches the consensus (model integrity)."""
    game = GameFactory.create()
    _line(game, "consensus", "-3", at=T0)
    _line(game, "consensus", "-10", at=LOCK + timedelta(seconds=1))
    _line(game, "Late Book", "-20", at=LOCK + timedelta(hours=1))
    line = consensus_line(game, LOCK)
    assert line is not None
    assert line.spread == Decimal("-3")
    assert [r.provider for r in lines_as_of(game, LOCK)] == ["consensus"]
    assert consensus_line(game, T0 - timedelta(seconds=1)) is None
    # A line fetched exactly at as_of is visible.
    _line(game, "At Lock", "-4", at=LOCK)
    assert {r.provider for r in lines_as_of(game, LOCK)} == {"consensus", "At Lock"}


def test_latest_row_per_provider_as_of() -> None:
    """Each provider contributes its newest row at or before ``as_of``."""
    game = GameFactory.create()
    _line(game, "A", "-3", at=T0)
    _line(game, "A", "-4", at=T0 + timedelta(days=1))
    _line(game, "A", "-5", at=T0 + timedelta(days=2))
    rows = lines_as_of(game, T0 + timedelta(days=1, hours=1))
    assert [r.spread for r in rows] == [Decimal("-4.00")]
