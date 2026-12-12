"""AP-style scoring of a set of ballots: a pure step with no database access.

A ballot lists up to 25 teams. First place is worth 25 points, 25th is worth 1
(the same ladder ``rankings.services.combine`` uses for Borda points), and a
team's total is the sum over the ballots. The order is strict:

1. more points,
2. more first-place votes,
3. listed on more ballots,
4. the better (lower) best single rank,
5. the team's name, then its id.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rankings.services.combine import BORDA_LADDER

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Tally:
    """One team's result over all ballots.

    ``rank`` is its place in the points order (26 and later are "also receiving
    votes"); ``high`` and ``low`` are the best and worst rank any ballot gave it.
    """

    key: int
    rank: int
    points: int
    first_place_votes: int
    voters: int
    high: int
    low: int


def points_for(rank: int) -> int:
    """Return the points a ballot gives a team at ``rank`` (25 for first, 1 for 25th)."""
    if not 1 <= rank <= BORDA_LADDER:
        raise ValueError(f"A ballot rank must be 1 to {BORDA_LADDER}, got {rank}.")
    return BORDA_LADDER + 1 - rank


def tally(
    ballots: Sequence[Mapping[int, int]], names: Mapping[int, str] | None = None
) -> list[Tally]:
    """Score ``ballots`` (each maps a team key to its rank) into one strict order.

    ``names`` gives the name tie-break; a team without one sorts by key.

    Raises:
        ValueError: If a ballot has a rank outside 1 to 25.
    """
    ranks_by_team: dict[int, list[int]] = {}
    for ballot in ballots:
        for key, rank in ballot.items():
            points_for(rank)  # rejects a rank outside the ladder
            ranks_by_team.setdefault(key, []).append(rank)
    rows = [
        (
            -sum(points_for(r) for r in ranks),
            -sum(1 for r in ranks if r == 1),
            -len(ranks),
            min(ranks),
            (names or {}).get(key, ""),
            key,
        )
        for key, ranks in ranks_by_team.items()
    ]
    rows.sort()
    result = [
        Tally(
            key=key,
            rank=place,
            points=-neg_points,
            first_place_votes=-neg_firsts,
            voters=-neg_voters,
            high=best,
            low=max(ranks_by_team[key]),
        )
        for place, (neg_points, neg_firsts, neg_voters, best, _name, key) in enumerate(
            rows, start=1
        )
    ]
    logger.debug("Tallied %d ballots into %d teams", len(ballots), len(result))
    return result
