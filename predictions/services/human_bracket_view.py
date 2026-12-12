"""Work out a hand-made bracket's games from its picks, and draw it.

A member picks a winner for each game, and a later game's two teams are the
winners they picked before it. Nothing is stored for a game except the winner,
so the matchups are rebuilt here from the field's seeds and the picks. A pick
that is not one of its game's two teams (the field changed, or an earlier pick
was changed) is dropped, and so is every pick that depended on it.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from predictions.services.bracket_formats import BracketFormat
from predictions.services.bracket_grading import BracketGrade, SlotGrade
from predictions.services.bracket_real import order_by_seed
from predictions.services.bracket_view import (
    GameCard,
    RoundColumn,
    TeamCell,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EntrySlot:
    """One game of a hand-made bracket as the picks so far leave it.

    ``home`` is the better seed. A side is None until the pick that feeds it is
    made. ``picked`` is None until the member chooses, and always one of the
    two teams when set.
    """

    slot: str
    round: int
    home: int | None
    away: int | None
    picked: int | None


@dataclass(frozen=True, slots=True)
class EntryLayout:
    """Every game of an entry, and the slots whose picks had to be dropped."""

    slots: tuple[EntrySlot, ...]
    dropped: tuple[str, ...]

    @property
    def picks(self) -> dict[str, int]:
        """Return the valid picks as ``{slot: team season id}``."""
        return {
            item.slot: item.picked for item in self.slots if item.picked is not None
        }


def entry_layout(
    fmt: BracketFormat, seeds: Mapping[int, int], picks: Mapping[str, int]
) -> EntryLayout:
    """Return the games of an entry built from ``picks``, dropping invalid ones."""
    seed_of = {team: seed for seed, team in seeds.items()}
    kept: dict[str, int] = {}
    slots: list[EntrySlot] = []
    dropped: list[str] = []
    for slot in fmt.ordered_slots():
        teams: list[int | None] = [
            seeds.get(side.seed)
            if side.seed is not None
            else kept.get(str(side.winner_of))
            for side in slot.sides
        ]
        wanted = picks.get(slot.id)
        first, second = teams
        if first is None or second is None:
            home, away = first or second, None
            picked = None
        else:
            home, away = order_by_seed(first, second, seed_of)
            picked = wanted if wanted in (home, away) else None
        if picked is not None:
            kept[slot.id] = picked
        elif wanted is not None:
            dropped.append(slot.id)
        slots.append(EntrySlot(slot.id, slot.round, home, away, picked))
    return EntryLayout(tuple(slots), tuple(dropped))


def entry_columns(
    fmt: BracketFormat,
    layout: EntryLayout,
    seeds: Mapping[int, int],
    grade: BracketGrade,
    names: Mapping[int, str],
) -> tuple[RoundColumn, ...]:
    """Return the member's bracket as round columns, each pick marked."""
    seed_of = {team: seed for seed, team in seeds.items()}
    grades: dict[str, SlotGrade] = {item.slot: item for item in grade.slots}
    by_slot = {item.slot: item for item in layout.slots}

    def cell(team: int | None, picked: int | None) -> TeamCell:
        """Build one side of a card."""
        if team is None:
            return TeamCell(None, None, "Waiting on an earlier pick")
        return TeamCell(team, seed_of.get(team), names.get(team, "?"), picked == team)

    columns: list[RoundColumn] = []
    for rnd in fmt.rounds:
        cards: list[GameCard] = []
        for slot in fmt.ordered_slots():
            if slot.round != rnd.number:
                continue
            item = by_slot[slot.id]
            slot_grade = grades[slot.id]
            cards.append(
                GameCard(
                    slot=slot.id,
                    home=cell(item.home, item.picked),
                    away=cell(item.away, item.picked),
                    status=slot_grade.status,
                    points=slot_grade.points,
                    earned=slot_grade.earned,
                    detail="Your pick" if item.picked is not None else "No pick made",
                )
            )
        columns.append(RoundColumn(rnd.number, rnd.name, rnd.points, tuple(cards)))
    return tuple(columns)
