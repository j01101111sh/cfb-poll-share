"""Computer-rating and BCS-style baselines, called at lock time (#460).

Each baseline names the better team for a game, using only data we had stored
before the pick locked. The call is saved on the pick (``Pick.baseline_calls``)
and graded once the game is final, the same way the AP and CFP calls are.

- **SP+, FPI, SRS, Elo**: the team with the higher rating wins. Ratings are
  graded straight up only, so no rating-to-margin conversion is needed (and no
  home-field guess is added: the call is the rating gap's sign). A tie, or a
  team missing from the snapshot, is no call.
- **BCS-style**: the team with the higher BCS-style score wins, built from the
  AP poll, the Coaches poll and the computer ratings known before the lock (see
  ``rankings.services.bcs``). Components with no data are left out of the
  average; equal scores are no call.

No lookahead: ratings come from ``release_before``, which only returns a
snapshot stored strictly before the lock. CFBD serves only the latest ratings,
so a backfilled season's snapshots carry today's timestamp and give no call for
past games. That is deliberate: it leaves those games out instead of grading on
hindsight. Polls are cut off at their ``first_seen_at`` like the AP baseline.
"""

import logging
from datetime import datetime
from typing import Final

from predictions.services.poll_lookup import poll_in_force
from rankings.services.bcs import computer_share, share
from stats.models import Game, PollEntry, PollType, RatingSystem
from stats.services.ratings import SYSTEM_ORDER, RatingSnapshot, release_before

logger = logging.getLogger(__name__)

BCS_KEY: Final = "bcs"

# Keys in the order the scorecard shows them.
BASELINE_KEYS: Final[tuple[str, ...]] = (*SYSTEM_ORDER, BCS_KEY)


def baseline_label(key: str) -> str:
    """Return the display name of a baseline key."""
    if key == BCS_KEY:
        return "BCS-style"
    return str(RatingSystem(key).label)


def _snapshots(game: Game, lock_at: datetime) -> dict[str, RatingSnapshot]:
    """Return each system's snapshot stored before ``lock_at`` (missing ones left out)."""
    found: dict[str, RatingSnapshot] = {}
    for system in SYSTEM_ORDER:
        snapshot = release_before(game.season_id, system, lock_at)
        if snapshot is not None and snapshot.entries:
            found[system] = snapshot
    return found


def _rating_call(snapshot: RatingSnapshot, home_id: int, away_id: int) -> bool | None:
    """Return True if the higher-rated team is home, None on a tie or a gap."""
    home = snapshot.entries.get(home_id)
    away = snapshot.entries.get(away_id)
    if home is None or away is None or home.value == away.value:
        return None
    return home.value > away.value


def _poll_ranks(
    game: Game, poll_type: PollType, lock_at: datetime
) -> dict[int, int] | None:
    """Return ``{team season id: rank}`` of the poll in force, None with no poll."""
    poll = poll_in_force(game, poll_type, lock_at)
    if poll is None:
        return None
    return dict(
        PollEntry.objects.filter(
            poll=poll,
            team_season_id__in=(game.home_team_season_id, game.away_team_season_id),
        ).values_list("team_season_id", "rank")
    )


def _bcs_score(
    team_id: int,
    polls: list[dict[int, int]],
    snapshots: dict[str, RatingSnapshot],
) -> float | None:
    """Return a team's BCS-style score from the available components, or None."""
    parts = [share(ranks.get(team_id)) for ranks in polls]
    if snapshots:
        parts.append(
            computer_share(
                [
                    entry.rank if (entry := s.entries.get(team_id)) else None
                    for s in snapshots.values()
                ]
            )
        )
    return sum(parts) / len(parts) if parts else None


def _bcs_call(
    game: Game, lock_at: datetime, snapshots: dict[str, RatingSnapshot]
) -> bool | None:
    """Return the BCS-style call: True for home, False for away, None for a tie."""
    polls = [
        ranks
        for poll_type in (PollType.AP, PollType.COACHES)
        if (ranks := _poll_ranks(game, poll_type, lock_at)) is not None
    ]
    home = _bcs_score(game.home_team_season_id, polls, snapshots)
    away = _bcs_score(game.away_team_season_id, polls, snapshots)
    if home is None or away is None or round(home, 9) == round(away, 9):
        return None
    return home > away


def baseline_calls(game: Game, lock_at: datetime) -> dict[str, bool]:
    """Return each rating and BCS-style call for ``game`` known before ``lock_at``.

    The value is True when the baseline favors the home team. A baseline with no
    call is left out of the result, never stored as a guess.
    """
    snapshots = _snapshots(game, lock_at)
    calls: dict[str, bool] = {}
    for system, snapshot in snapshots.items():
        call = _rating_call(
            snapshot, game.home_team_season_id, game.away_team_season_id
        )
        if call is not None:
            calls[system] = call
    bcs = _bcs_call(game, lock_at, snapshots)
    if bcs is not None:
        calls[BCS_KEY] = bcs
    return calls
