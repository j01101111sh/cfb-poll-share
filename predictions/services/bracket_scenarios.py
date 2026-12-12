"""Simple clinching and elimination scenarios for a bracket pool (#503).

Once the semifinals are set, only the last two rounds are left to play, so every
way the rest of the playoff can end is small enough to list: at most three games
and eight outcomes in the 12-team format. Each outcome is scored for every entry
with the normal bracket grading, and an entry's fate is read from the results:

- **clinched**: it finishes first (or tied for first) in every outcome;
- **eliminated**: it finishes first (or tied for first) in none;
- **alive**: it does in some outcomes, and those outcomes are listed.

Nothing is guessed about how likely an outcome is. Ties for first are shared.
"""

import itertools
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import grade_picks
from predictions.services.bracket_real import RealSlot

logger = logging.getLogger(__name__)

# Rounds that may still be open when scenarios are shown: the semifinal and final.
OPEN_ROUNDS = 2


class Fate(StrEnum):
    """Where an entry stands in the race for first place."""

    CLINCHED = "clinched"
    ALIVE = "alive"
    ELIMINATED = "eliminated"


@dataclass(frozen=True, slots=True)
class EntryFate:
    """One entry's fate and the outcomes in which it finishes first.

    ``winning_outcomes`` holds indexes into ``Scenarios.outcomes``.
    """

    fate: Fate
    winning_outcomes: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Scenarios:
    """Every outcome of the games still to play, and each entry's fate.

    ``outcomes`` is a tuple of descriptions such as ``"Semifinal: Texas;
    Final: Oregon"``. ``fates`` is keyed by the key each entry was given.
    """

    outcomes: tuple[str, ...]
    fates: dict[str, EntryFate]


def scenarios_ready(fmt: BracketFormat, real: Mapping[str, RealSlot]) -> bool:
    """Return whether the semifinals are set and something is still to play.

    That means every game before the last two rounds has a winner, and at least
    one game does not.
    """
    first_open = fmt.rounds[-OPEN_ROUNDS].number
    slots = fmt.ordered_slots()
    early_done = all(
        real[slot.id].winner is not None for slot in slots if slot.round < first_open
    )
    return early_done and any(real[slot.id].winner is None for slot in slots)


def _simulate(
    fmt: BracketFormat,
    seeds: Mapping[int, int],
    real: Mapping[str, RealSlot],
    bits: Sequence[int],
) -> tuple[dict[str, RealSlot], list[tuple[int, int]]]:
    """Play the open games with ``bits`` (0 home side, 1 away side) and return the bracket.

    Also returns ``(round, winner)`` for each game that was open, in order.
    """
    results: dict[str, RealSlot] = {}
    played: list[tuple[int, int]] = []
    open_index = 0
    for slot in fmt.ordered_slots():
        actual = real[slot.id]
        if actual.winner is not None:
            results[slot.id] = actual
            continue
        entrants = [
            seeds[side.seed]
            if side.seed is not None
            else results[str(side.winner_of)].winner
            for side in slot.sides
        ]
        first, second = entrants
        if first is None or second is None:
            raise ValueError(f"Slot {slot.id} has no teams yet.")
        winner = (first, second)[bits[open_index]]
        open_index += 1
        results[slot.id] = RealSlot(slot.id, slot.round, first, second, None, winner)
        played.append((slot.round, winner))
    return results, played


def pool_scenarios(
    fmt: BracketFormat,
    seeds: Mapping[int, int],
    real: Mapping[str, RealSlot],
    entries: Mapping[str, Mapping[str, int | None]],
    names: Mapping[int, str],
) -> Scenarios | None:
    """Return the outcomes left and each entry's fate, or None before they are set.

    ``entries`` maps a key to that entry's picks (slot to team season id).
    """
    if not entries or not scenarios_ready(fmt, real):
        return None
    open_count = sum(1 for slot in fmt.ordered_slots() if real[slot.id].winner is None)
    round_names = {rnd.number: rnd.name for rnd in fmt.rounds}
    outcomes: list[str] = []
    totals: dict[str, list[int]] = {key: [] for key in entries}
    for bits in itertools.product((0, 1), repeat=open_count):
        simulated, played = _simulate(fmt, seeds, real, bits)
        outcomes.append(
            "; ".join(
                f"{round_names[number]}: {names.get(winner, '?')}"
                for number, winner in played
            )
        )
        for key, picks in entries.items():
            totals[key].append(grade_picks(fmt, picks, simulated).earned)
    best = [max(totals[key][i] for key in entries) for i in range(len(outcomes))]
    fates: dict[str, EntryFate] = {}
    for key in entries:
        wins = tuple(
            i for i, best_total in enumerate(best) if totals[key][i] == best_total
        )
        if len(wins) == len(outcomes):
            fate = Fate.CLINCHED
        elif not wins:
            fate = Fate.ELIMINATED
        else:
            fate = Fate.ALIVE
        fates[key] = EntryFate(fate, wins)
    return Scenarios(tuple(outcomes), fates)
