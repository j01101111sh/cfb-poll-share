"""Grade a bracket against the real results, and against two baselines.

Scoring is March Madness style (Josh, 2026-12-08): a correct pick earns the
round's points, which grow each round and live in the format. A pick scores
only if the picked team really wins *that game*, so a team picked to go deep
that loses early earns nothing later, even if the real matchup changed. There
is no partial credit.

Baselines:

- **Committee seeds**: the better seed wins every game, picked up front like a
  model's bracket and scored by the same rules.
- **Vegas favorites**: the consensus favorite at kickoff in each *real* game.
  It is picked game by game, so it sees the real matchups that a bracket
  filled in up front cannot. A game with no line or no real matchup yet is a
  "no call". Read it as a ceiling-style comparison, not a like-for-like one.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from predictions.models import Bracket, BracketPick
from predictions.services.baselines import vegas_baseline_pick
from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_real import RealSlot
from predictions.services.lock_window import lock_deadline

logger = logging.getLogger(__name__)


class SlotStatus(StrEnum):
    """Where one pick stands."""

    CORRECT = "correct"
    WRONG = "wrong"
    PENDING = "pending"
    NO_CALL = "no_call"


@dataclass(frozen=True, slots=True)
class SlotGrade:
    """One slot's pick and what it earned so far."""

    slot: str
    round: int
    picked: int | None
    status: SlotStatus
    earned: int
    points: int


@dataclass(frozen=True, slots=True)
class BracketGrade:
    """A whole bracket's grade.

    ``earned`` is points banked so far; ``still_possible`` is what pending picks
    could still add; ``total_possible`` is a perfect bracket.
    """

    slots: tuple[SlotGrade, ...]
    earned: int
    still_possible: int
    total_possible: int
    correct: int
    wrong: int
    pending: int
    no_call: int

    @property
    def best_case(self) -> int:
        """Return the most this bracket can still finish with."""
        return self.earned + self.still_possible


def eliminated_teams(real: Mapping[str, RealSlot]) -> set[int]:
    """Return the team season ids that lost a real game."""
    losers: set[int] = set()
    for slot in real.values():
        if slot.winner is None or slot.home is None or slot.away is None:
            continue
        losers.add(slot.away if slot.winner == slot.home else slot.home)
    return losers


def grade_picks(
    fmt: BracketFormat,
    picks: Mapping[str, int | None],
    real: Mapping[str, RealSlot],
) -> BracketGrade:
    """Grade ``picks`` (slot id to team season id; None is no call) against ``real``.

    A pick on a game still to play is pending, unless its team already lost a
    real game, in which case it can never score and counts as wrong.
    """
    out = eliminated_teams(real)
    grades: list[SlotGrade] = []
    for slot in fmt.ordered_slots():
        points = fmt.round(slot.round).points
        picked = picks.get(slot.id)
        actual = real[slot.id].winner
        if picked is None:
            status = SlotStatus.NO_CALL
        elif actual is not None:
            status = SlotStatus.CORRECT if picked == actual else SlotStatus.WRONG
        elif picked in out:
            status = SlotStatus.WRONG
        else:
            status = SlotStatus.PENDING
        grades.append(
            SlotGrade(
                slot=slot.id,
                round=slot.round,
                picked=picked,
                status=status,
                earned=points if status is SlotStatus.CORRECT else 0,
                points=points,
            )
        )

    def count(status: SlotStatus) -> int:
        """Return how many slots have ``status``."""
        return sum(1 for grade in grades if grade.status is status)

    return BracketGrade(
        slots=tuple(grades),
        earned=sum(grade.earned for grade in grades),
        still_possible=sum(
            grade.points for grade in grades if grade.status is SlotStatus.PENDING
        ),
        total_possible=sum(grade.points for grade in grades),
        correct=count(SlotStatus.CORRECT),
        wrong=count(SlotStatus.WRONG),
        pending=count(SlotStatus.PENDING),
        no_call=count(SlotStatus.NO_CALL),
    )


def grade_bracket(
    bracket: Bracket,
    fmt: BracketFormat,
    real: Mapping[str, RealSlot],
    picks: list[BracketPick] | None = None,
) -> BracketGrade:
    """Grade a stored bracket's picks. ``picks`` saves a query when already loaded."""
    rows = (
        picks
        if picks is not None
        else list(BracketPick.objects.filter(bracket=bracket))
    )
    return grade_picks(fmt, {row.slot: row.picked_team_season_id for row in rows}, real)


def chalk_picks(fmt: BracketFormat, seeds: Mapping[int, int]) -> dict[str, int]:
    """Return the committee-seed bracket: the better seed wins every game."""
    seed_of = {team: seed for seed, team in seeds.items()}
    winners: dict[str, int] = {}
    for slot in fmt.ordered_slots():
        entrants = [
            seeds[side.seed] if side.seed is not None else winners[str(side.winner_of)]
            for side in slot.sides
        ]
        winners[slot.id] = min(entrants, key=lambda team: seed_of[team])
    return winners


def vegas_picks(
    fmt: BracketFormat, real: Mapping[str, RealSlot]
) -> dict[str, int | None]:
    """Return the Vegas favorite of each real game, None where there is no call.

    The line is the consensus known at the game's lock deadline (kickoff), so
    nothing after kickoff is read. A slot with no real game yet has no call.
    """
    picks: dict[str, int | None] = {}
    for slot in fmt.ordered_slots():
        game = real[slot.id].game
        deadline = lock_deadline(game) if game is not None else None
        favorite_home = (
            vegas_baseline_pick(game, deadline)
            if game is not None and deadline is not None
            else None
        )
        if game is None or favorite_home is None:
            picks[slot.id] = None
        else:
            picks[slot.id] = (
                game.home_team_season_id if favorite_home else game.away_team_season_id
            )
    return picks
