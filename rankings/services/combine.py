"""Merge several orderings of the same items into one, by weight.

A pure step with no database or CFBD access. Consensus rankings use it to merge
polls, member rankings and computer ratings; multi-step rankings (E14-17) are
meant to reuse it for stage-by-stage combining.

Every method turns a source's rank into points, then takes the weighted mean over
the sources, so scores stay comparable whatever the number of sources:

- ``average_rank``: the points are the rank itself. Lower is better.
- ``borda``: ``max(0, 26 - rank)``, the poll ladder (25 for first, 1 for 25th,
  0 for lower or unlisted). Higher is better.
- ``normalized``: ``(size - rank + 1) / size`` where ``size`` is how many items the
  source ranks, so first is 1 and a long list does not outweigh a short one.
  Higher is better.

An item a source does not list follows the unranked rule: ``placeholder`` gives
it the rank just below that source's list (``size + 1``, zero Borda and
normalized points), ``listed_only`` leaves the source out of that item's mean.

Ties on the score break by (1) more sources listing the item, (2) the best single
rank, (3) the item's name, so the result is always one strict order.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rankings.models.ranking_config import CombineMethod, UnrankedRule

logger = logging.getLogger(__name__)

# Borda points follow the polls' 25-place ladder.
BORDA_LADDER = 25

# Scores are compared to this many decimal places, so float noise is not a tie-breaker.
_PLACES = 9


@dataclass(frozen=True, slots=True)
class RankedSource:
    """One ordering to merge.

    ``ranks`` maps an item (a team season id) to its rank, 1 for best. ``size``
    is how many items the source ranks, which can exceed ``len(ranks)`` only if
    the caller trimmed the list.
    """

    label: str
    weight: float
    ranks: Mapping[int, int]
    size: int

    @classmethod
    def of(cls, label: str, weight: float, ranks: Mapping[int, int]) -> RankedSource:
        """Build a source whose size is the number of items it ranks."""
        return cls(label=label, weight=weight, ranks=ranks, size=len(ranks))


@dataclass(frozen=True, slots=True)
class CombinedItem:
    """One item of the merged order.

    ``score`` is the weighted mean the method produced (a rank for
    ``average_rank``, points for the others). ``listed`` counts the sources that
    list the item and ``best`` is its best single rank.
    """

    key: int
    rank: int
    score: float
    listed: int
    best: int


def _points(method: str, rank: int | None, size: int) -> float:
    """Return what ``rank`` is worth in ``method``; ``None`` is an unlisted item."""
    match method:
        case CombineMethod.AVERAGE_RANK:
            return float(size + 1 if rank is None else rank)
        case CombineMethod.BORDA:
            return 0.0 if rank is None else float(max(0, BORDA_LADDER + 1 - rank))
        case CombineMethod.NORMALIZED:
            return 0.0 if rank is None else (size - rank + 1) / size
        case _:
            raise ValueError(f"Unknown combine method: {method!r}")


def lower_is_better(method: str) -> bool:
    """Return whether a smaller score is the better one for ``method``."""
    return method == CombineMethod.AVERAGE_RANK


def combine(
    sources: Sequence[RankedSource],
    method: str,
    rule: str,
    names: Mapping[int, str] | None = None,
    limit: int | None = None,
) -> list[CombinedItem]:
    """Merge ``sources`` into one strictly ordered list, best first.

    ``names`` gives the final tie-break; items without one sort by key. Only
    items that at least one source lists are considered. ``limit`` keeps the top
    items.

    Raises:
        ValueError: If there are no sources, a weight is not positive, or the
            method or rule is unknown.
    """
    if not sources:
        raise ValueError("Combine needs at least one source.")
    if any(source.weight <= 0 for source in sources):
        raise ValueError("Source weights must be positive.")
    if rule not in UnrankedRule.values:
        raise ValueError(f"Unknown unranked rule: {rule!r}")
    _points(method, None, 1)  # rejects an unknown method before any work
    items = {key for source in sources for key in source.ranks}
    scored: list[tuple[float, int, int, str, int]] = []
    sign = 1.0 if lower_is_better(method) else -1.0
    for key in items:
        total = 0.0
        weight_sum = 0.0
        listed = 0
        best = min(s.ranks[key] for s in sources if key in s.ranks)
        for source in sources:
            rank = source.ranks.get(key)
            if rank is None and rule == UnrankedRule.LISTED_ONLY:
                continue
            total += source.weight * _points(method, rank, source.size)
            weight_sum += source.weight
            listed += rank is not None
        score = total / weight_sum
        scored.append((score, listed, best, (names or {}).get(key, ""), key))
    scored.sort(
        key=lambda s: (
            round(sign * s[0], _PLACES),
            -s[1],
            s[2],
            s[3],
            s[4],
        )
    )
    merged = [
        CombinedItem(key=key, rank=place, score=score, listed=listed, best=best)
        for place, (score, listed, best, _name, key) in enumerate(scored, start=1)
    ]
    logger.debug("Combined %d sources into %d items", len(sources), len(merged))
    return merged[:limit]
