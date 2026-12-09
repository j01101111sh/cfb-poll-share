"""Bracket formats as data: team count, rounds, points and the tree of games.

A format lives in ``predictions/data/bracket_formats.json``, which is versioned
in git and validated when it loads. Supporting another playoff size (the
24-team field planned for next season) is a new entry in that file, not new
code: the tree is a list of slots, and each slot's two sides are either a seed
or the winner of an earlier slot. Seeds that appear first in a later round are
that format's byes.

A format is copied by value into each bracket when it locks
(``BracketFormat.to_dict``), so editing the file never changes a bracket that
already exists.
"""

import json
import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# The file's format version. Bump it when the shape of an entry changes.
FILE_FORMAT_VERSION = 1

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "bracket_formats.json"

_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
MAX_SLUG_LENGTH = 30


class BracketFormatError(ValueError):
    """A bracket format is missing, malformed or inconsistent."""


class UnknownFormatError(LookupError):
    """No format has the requested slug."""


@dataclass(frozen=True, slots=True)
class Side:
    """One side of a game: a fixed seed, or the winner of an earlier slot."""

    seed: int | None = None
    winner_of: str | None = None


@dataclass(frozen=True, slots=True)
class Round:
    """One round: its name, what a correct pick earns and where it is played."""

    number: int
    name: str
    points: int
    neutral_site: bool


@dataclass(frozen=True, slots=True)
class Slot:
    """One game of the tree. Which side is "home" is decided by seed, not here."""

    id: str
    round: int
    sides: tuple[Side, Side]


@dataclass(frozen=True, slots=True)
class BracketFormat:
    """A validated playoff format."""

    slug: str
    name: str
    team_count: int
    rounds: tuple[Round, ...]
    slots: tuple[Slot, ...]

    def slot(self, slot_id: str) -> Slot:
        """Return the slot with ``slot_id`` or raise ``KeyError``."""
        for slot in self.slots:
            if slot.id == slot_id:
                return slot
        raise KeyError(slot_id)

    def round(self, number: int) -> Round:
        """Return round ``number`` (counted from 1)."""
        return self.rounds[number - 1]

    @property
    def byes(self) -> tuple[int, ...]:
        """Return the seeds that skip the first round, best seed first."""
        first = {
            side.seed
            for slot in self.slots
            if slot.round == 1
            for side in slot.sides
            if side.seed is not None
        }
        later = {
            side.seed
            for slot in self.slots
            if slot.round > 1
            for side in slot.sides
            if side.seed is not None
        }
        return tuple(sorted(later - first))

    def ordered_slots(self) -> tuple[Slot, ...]:
        """Return the slots round by round, in file order within a round."""
        return tuple(sorted(self.slots, key=lambda slot: slot.round))

    def to_dict(self) -> dict[str, Any]:
        """Return the format as plain JSON data, the way it is stored on a bracket."""
        return {
            "slug": self.slug,
            "name": self.name,
            "team_count": self.team_count,
            "rounds": [
                {
                    "number": item.number,
                    "name": item.name,
                    "points": item.points,
                    "neutral_site": item.neutral_site,
                }
                for item in self.rounds
            ],
            "slots": [
                {
                    "id": slot.id,
                    "round": slot.round,
                    "sides": [
                        {"seed": side.seed}
                        if side.seed is not None
                        else {"winner_of": side.winner_of}
                        for side in slot.sides
                    ],
                }
                for slot in self.slots
            ],
        }


def _fail(where: str, message: str) -> BracketFormatError:
    """Return an error that names where the problem is."""
    return BracketFormatError(f"{where}: {message}")


def _int(where: str, raw: object, *, minimum: int) -> int:
    """Return ``raw`` as an int of at least ``minimum`` (bools are refused)."""
    if not isinstance(raw, int) or isinstance(raw, bool) or raw < minimum:
        raise _fail(where, f"must be a whole number of at least {minimum}")
    return raw


def _text(where: str, raw: object) -> str:
    """Return a non-empty string or raise."""
    if not isinstance(raw, str) or not raw.strip():
        raise _fail(where, "must be a non-empty string")
    return raw.strip()


def _parse_side(where: str, raw: object) -> Side:
    """Return a side: exactly one of ``seed`` or ``winner_of``."""
    if not isinstance(raw, dict) or set(raw) not in ({"seed"}, {"winner_of"}):
        raise _fail(where, 'a side is {"seed": n} or {"winner_of": "slot-id"}')
    if "seed" in raw:
        return Side(seed=_int(f"{where}.seed", raw["seed"], minimum=1))
    return Side(winner_of=_text(f"{where}.winner_of", raw["winner_of"]))


def _parse_rounds(where: str, raw: object) -> tuple[Round, ...]:
    """Return the rounds, which must be numbered 1, 2, 3... in order."""
    if not isinstance(raw, list) or not raw:
        raise _fail(where, "needs at least one round")
    rounds: list[Round] = []
    for index, item in enumerate(raw, start=1):
        here = f"{where}[{index}]"
        if not isinstance(item, dict):
            raise _fail(here, "must be an object")
        number = _int(f"{here}.number", item.get("number"), minimum=1)
        if number != index:
            raise _fail(here, f"rounds must be numbered in order, expected {index}")
        neutral = item.get("neutral_site")
        if not isinstance(neutral, bool):
            raise _fail(f"{here}.neutral_site", "must be true or false")
        rounds.append(
            Round(
                number=number,
                name=_text(f"{here}.name", item.get("name")),
                points=_int(f"{here}.points", item.get("points"), minimum=1),
                neutral_site=neutral,
            )
        )
    return tuple(rounds)


def _parse_slots(where: str, raw: object, round_count: int) -> tuple[Slot, ...]:
    """Return the slots. Each slot has an id, a round and two sides."""
    if not isinstance(raw, list) or not raw:
        raise _fail(where, "needs at least one slot")
    slots: list[Slot] = []
    for index, item in enumerate(raw, start=1):
        here = f"{where}[{index}]"
        if not isinstance(item, dict):
            raise _fail(here, "must be an object")
        sides = item.get("sides")
        if not isinstance(sides, list) or len(sides) != 2:
            raise _fail(f"{here}.sides", "needs exactly two sides")
        number = _int(f"{here}.round", item.get("round"), minimum=1)
        if number > round_count:
            raise _fail(f"{here}.round", "is not one of the format's rounds")
        slots.append(
            Slot(
                id=_text(f"{here}.id", item.get("id")),
                round=number,
                sides=(
                    _parse_side(f"{here}.sides[1]", sides[0]),
                    _parse_side(f"{here}.sides[2]", sides[1]),
                ),
            )
        )
    return tuple(slots)


def _check_tree(where: str, team_count: int, slots: Sequence[Slot]) -> None:
    """Check the tree is one single-elimination bracket over seeds 1..team_count."""
    ids = Counter(slot.id for slot in slots)
    duplicates = sorted(slot_id for slot_id, count in ids.items() if count > 1)
    if duplicates:
        raise _fail(where, f"duplicate slot ids: {', '.join(duplicates)}")
    if len(slots) != team_count - 1:
        raise _fail(where, f"{team_count} teams need {team_count - 1} games")
    by_id = {slot.id: slot for slot in slots}
    seeds = Counter(
        side.seed for slot in slots for side in slot.sides if side.seed is not None
    )
    if set(seeds) != set(range(1, team_count + 1)) or max(seeds.values()) != 1:
        raise _fail(where, f"each seed from 1 to {team_count} must appear exactly once")
    feeds = Counter(
        side.winner_of
        for slot in slots
        for side in slot.sides
        if side.winner_of is not None
    )
    for slot in slots:
        for side in slot.sides:
            if side.winner_of is None:
                continue
            feeder = by_id.get(side.winner_of)
            if feeder is None:
                raise _fail(where, f"{slot.id} reads unknown slot {side.winner_of}")
            if feeder.round >= slot.round:
                raise _fail(where, f"{slot.id} reads {feeder.id}, which is not earlier")
    if any(count > 1 for count in feeds.values()):
        raise _fail(where, "a slot's winner can advance to only one game")
    finals = [slot for slot in slots if slot.id not in feeds]
    last = max(slot.round for slot in slots)
    if len(finals) != 1 or finals[0].round != last:
        raise _fail(where, "the tree must end in one game in the last round")


def parse_format(raw: object, where: str = "format") -> BracketFormat:
    """Validate one format's JSON data and return it.

    Raises ``BracketFormatError`` naming the first problem found.
    """
    if not isinstance(raw, dict):
        raise _fail(where, "must be an object")
    slug = _text(f"{where}.slug", raw.get("slug"))
    if not _SLUG.fullmatch(slug) or len(slug) > MAX_SLUG_LENGTH:
        raise _fail(f"{where}.slug", "must be a short lowercase slug")
    team_count = _int(f"{where}.team_count", raw.get("team_count"), minimum=2)
    rounds = _parse_rounds(f"{where}.rounds", raw.get("rounds"))
    slots = _parse_slots(f"{where}.slots", raw.get("slots"), len(rounds))
    _check_tree(where, team_count, slots)
    return BracketFormat(
        slug=slug,
        name=_text(f"{where}.name", raw.get("name")),
        team_count=team_count,
        rounds=rounds,
        slots=slots,
    )


def load_formats(path: Path = DEFAULT_PATH) -> tuple[BracketFormat, ...]:
    """Read and validate every format in the file at ``path``."""
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BracketFormatError(f"Cannot read {path.name}: {error}") from error
    if not isinstance(data, dict) or data.get("version") != FILE_FORMAT_VERSION:
        raise BracketFormatError(f"{path.name}: expected version {FILE_FORMAT_VERSION}")
    raw_formats = data.get("formats")
    if not isinstance(raw_formats, list) or not raw_formats:
        raise BracketFormatError(f"{path.name}: needs a non-empty 'formats' list")
    formats = tuple(
        parse_format(item, f"formats[{index}]")
        for index, item in enumerate(raw_formats, start=1)
    )
    slugs = Counter(item.slug for item in formats)
    repeated = sorted(slug for slug, count in slugs.items() if count > 1)
    if repeated:
        raise BracketFormatError(f"Duplicate format slugs: {', '.join(repeated)}")
    return formats


@lru_cache(maxsize=1)
def _shipped() -> Mapping[str, BracketFormat]:
    """Return the shipped formats by slug, read once per process."""
    return {item.slug: item for item in load_formats()}


def shipped_formats() -> tuple[BracketFormat, ...]:
    """Return the formats that ship with the app, in file order."""
    return tuple(_shipped().values())


def get_format(slug: str) -> BracketFormat:
    """Return the shipped format with ``slug`` or raise ``UnknownFormatError``."""
    try:
        return _shipped()[slug]
    except KeyError:
        raise UnknownFormatError(slug) from None
