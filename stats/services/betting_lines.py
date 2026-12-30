"""Read stored betting lines: the line as of a time, the favorite, the consensus.

The consensus rule (E5-11) is a query, not a stored flag, so it can change
without a data migration:

1. If a provider named ``consensus`` has a row, use its latest row.
2. Otherwise take the median of the other providers' latest rows, separately
   for spread, opening spread, total and opening total, ignoring providers
   that have no value for that field. For an even count the median is the mean
   of the two middle values.

Every read takes ``as_of``, and only rows with ``fetched_at <= as_of`` count,
so a pick locked at ``as_of`` can never see a later line (no lookahead).
"""

import logging
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from stats.models import BettingLine, Game

logger = logging.getLogger(__name__)

CONSENSUS_PROVIDER = "consensus"


class Favorite(StrEnum):
    """Which side a spread favors."""

    HOME = "home"
    AWAY = "away"


class ConsensusSource(StrEnum):
    """How a consensus line was built."""

    PROVIDER = "provider"
    MEDIAN = "median"


@dataclass(frozen=True, slots=True)
class ConsensusLine:
    """The one line per game that grading and picks use.

    ``spread`` is from the home team's perspective (negative: home favored).
    ``fetched_at`` is the newest fetch that contributed.
    """

    spread: Decimal | None
    spread_open: Decimal | None
    total: Decimal | None
    total_open: Decimal | None
    fetched_at: datetime
    source: ConsensusSource
    providers: int

    @property
    def favorite(self) -> Favorite | None:
        """Return the favored side, or None if there is no spread or it is 0."""
        return favorite_for(self.spread)


def favorite_for(spread: Decimal | None) -> Favorite | None:
    """Return the favorite for a home-perspective ``spread``.

    Negative means the home team is favored and positive the away team. A
    spread of 0 (pick'em) or a missing spread has no favorite.
    """
    if spread is None or spread == 0:
        return None
    return Favorite.HOME if spread < 0 else Favorite.AWAY


def lines_as_of(game: Game, as_of: datetime) -> list[BettingLine]:
    """Return each provider's latest line for ``game`` fetched at or before ``as_of``."""
    return latest_by_provider(
        BettingLine.objects.filter(game=game, fetched_at__lte=as_of).order_by(
            "fetched_at", "pk"
        )
    )


def latest_by_provider(rows: Iterable[BettingLine]) -> list[BettingLine]:
    """Return each provider's latest row from ``rows``, given oldest first."""
    latest: dict[str, BettingLine] = {}
    for row in rows:
        latest[row.provider] = row  # later fetches overwrite earlier ones
    return sorted(latest.values(), key=lambda row: row.provider)


def _median(values: list[Decimal]) -> Decimal | None:
    """Return the median of ``values``, or None if there are none."""
    return statistics.median(values) if values else None


def consensus_line(game: Game, as_of: datetime) -> ConsensusLine | None:
    """Return the consensus line for ``game`` as it stood at ``as_of``.

    Returns None when no line had been fetched by then.
    """
    return consensus_of(lines_as_of(game, as_of))


def consensus_of(rows: list[BettingLine]) -> ConsensusLine | None:
    """Return the consensus of each provider's latest line, or None with no rows."""
    if not rows:
        return None
    for row in rows:
        if row.provider.lower() == CONSENSUS_PROVIDER:
            return ConsensusLine(
                spread=row.spread,
                spread_open=row.spread_open,
                total=row.total,
                total_open=row.total_open,
                fetched_at=row.fetched_at,
                source=ConsensusSource.PROVIDER,
                providers=1,
            )

    def column(name: str) -> Decimal | None:
        """Return the median of one field across providers."""
        values = [v for r in rows if (v := getattr(r, name)) is not None]
        return _median(values)

    return ConsensusLine(
        spread=column("spread"),
        spread_open=column("spread_open"),
        total=column("total"),
        total_open=column("total_open"),
        fetched_at=max(row.fetched_at for row in rows),
        source=ConsensusSource.MEDIAN,
        providers=len(rows),
    )
