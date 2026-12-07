"""Turn real CFBD responses into synthetic ones with the same shape.

CollegeFootballData's terms do not allow republishing its data as a dataset, and
this repository is public. The test fixtures therefore must not hold real
records. ``Anonymizer`` rewrites a recorded body so that:

* every name (team, conference, venue, player, event) and every id is replaced
  by an invented one, always the same one for the same real value, so teams and
  players still line up from one file to the next;
* every number is nudged by a seeded factor, so no figure is the real one, while
  the things the parsers and tests depend on stay true: scores add up to their
  line scores, a spread agrees with its formatted text, poll ranks stay in order
  and rates stay between 0 and 1;
* keys, types, nulls, nesting, enumerations (``classification``, provider and
  poll names, stat categories), the spread sign convention and the edge cases of
  the real data (missing scores, lower-division rows, the ``totalOpportunies``
  typo key) are kept.

Nothing is random: everything derives from a SHA-256 of the seed and the real
value, so a run is reproducible and two runs give the same output. Unknown
fields are anonymized generically (strings hashed, numbers nudged) rather than
copied, so a response with a new field fails safe.

``record_all`` always anonymizes before it writes, and ``assert_no_leaks``
re-reads the output for any real name it saw.
"""

import hashlib
import logging
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Final

from stats.services.cfbd_types import JSONValue

logger = logging.getLogger(__name__)

SEED: Final = "cfb-poll-share/synthetic/v1"
# Written to the manifest so a recording is never anonymized twice.
MARKER: Final = "anonymized"

type Record = dict[str, JSONValue]


class AnonymizationLeakError(Exception):
    """Output still holds a real name that went in."""


_PREFIXES: Final = [
    "Ald",
    "Bram",
    "Cald",
    "Dun",
    "Elbe",
    "Fenn",
    "Garr",
    "Halv",
    "Ilm",
    "Jorv",
    "Kest",
    "Lorn",
    "Marl",
    "Norv",
    "Orm",
    "Pell",
    "Quar",
    "Rav",
    "Sel",
    "Tarn",
    "Ulm",
    "Vane",
    "Wex",
    "Yarr",
    "Zeld",
    "Ash",
    "Birk",
    "Corv",
    "Drem",
    "Eld",
    "Fal",
    "Gorm",
    "Harl",
    "Iver",
    "Jask",
    "Kell",
    "Lund",
    "Mosk",
    "Nes",
    "Oste",
    "Perr",
    "Quil",
    "Rusk",
    "Sark",
    "Thorn",
    "Ustr",
    "Vell",
    "Wend",
    "Yell",
    "Zorn",
    "Amber",
    "Bexl",
    "Crest",
    "Dorn",
    "Embr",
    "Frost",
    "Gill",
    "Hesk",
    "Isl",
    "Jenn",
    "Korb",
    "Lamb",
    "Murr",
    "Nord",
    "Olm",
    "Prest",
    "Quen",
    "Ridg",
    "Stav",
    "Tull",
    "Umb",
    "Vorn",
    "Wick",
    "Yaw",
    "Zim",
]
_ENDINGS: Final = [
    "ford",
    "ton",
    "ville",
    "field",
    "port",
    "mont",
    "dale",
    "wick",
    "burg",
    "haven",
    "ridge",
    "moor",
    "stead",
    "bury",
    "mere",
]
_QUALIFIERS: Final = (
    "{}",
    "{}",
    "{} State",
    "{} Tech",
    "Southern {}",
    "Northern {}",
    "Western {}",
    "Eastern {}",
    "{} Polytechnic",
    "Central {}",
    "{} College",
    "{} Christian",
)
_MASCOTS: Final = (
    (
        "Herons,Marmots,Lanterns,Foxhounds,Voyagers,Kestrels,Ironwolves,Otters,Comets,"
        "Rooks,Sentinels,Wrens,Mariners,Harriers,Gryphons,Tinkers,Pilots,Drifters,"
        "Beacons,Stoats,Larks,Anvils,Corsairs,Dynamos,Falcons-of-Ash,Glaciers,Hornets-of-Ash,"
        "Ibexes,Jackdaws,Kodiaks-of-Elm,Lynxes-of-Fen,Magpies,Nomads,Orcas-of-Elm,"
        "Pelicans-of-Fen,Quokkas,Ravens-of-Elm,Salamanders,Thrushes,Unicorns-of-Elm"
    )
    .replace("-", " ")
    .split(",")
)
_FIRST_NAMES: Final = [
    "Aaron",
    "Abel",
    "Adrian",
    "Alden",
    "Amari",
    "Andre",
    "Archer",
    "Ashton",
    "Austin",
    "Beck",
    "Beau",
    "Bennett",
    "Blaine",
    "Boone",
    "Brady",
    "Brent",
    "Brock",
    "Caleb",
    "Calder",
    "Carter",
    "Cedric",
    "Chase",
    "Clay",
    "Colby",
    "Cormac",
    "Dale",
    "Damon",
    "Darius",
    "Dean",
    "Derek",
    "Devin",
    "Dexter",
    "Dominic",
    "Drew",
    "Dwight",
    "Easton",
    "Elias",
    "Emmett",
    "Eric",
    "Ezra",
    "Felix",
    "Finn",
    "Flynn",
    "Gage",
    "Garrett",
    "Gideon",
    "Grant",
    "Hayes",
    "Hugo",
    "Isaac",
    "Ivan",
    "Jabari",
    "Jace",
    "Jalen",
    "Jasper",
    "Jared",
    "Jonah",
    "Jude",
    "Kai",
    "Keegan",
    "Kellen",
    "Kenji",
    "Knox",
    "Landon",
    "Lennox",
    "Levi",
    "Lucas",
    "Malik",
    "Marcus",
    "Mason",
    "Micah",
    "Miles",
    "Nash",
    "Nolan",
    "Orion",
    "Owen",
    "Paxton",
    "Quincy",
    "Reid",
    "Rhett",
    "Ronan",
    "Rowan",
    "Sawyer",
    "Seth",
    "Silas",
    "Tate",
    "Theo",
    "Toby",
    "Tristan",
    "Tyson",
    "Victor",
    "Wade",
    "Walker",
    "Weston",
    "Xavier",
    "Yusuf",
    "Zane",
]
_LAST_NAMES: Final = [
    "Abbot",
    "Alder",
    "Ames",
    "Ashby",
    "Bailey",
    "Barlow",
    "Beacham",
    "Bell",
    "Birch",
    "Blythe",
    "Boyd",
    "Brandt",
    "Briggs",
    "Burke",
    "Calloway",
    "Carver",
    "Chandler",
    "Clarke",
    "Coburn",
    "Cole",
    "Cutler",
    "Dalton",
    "Dane",
    "Dawes",
    "Dunmore",
    "Eames",
    "Ellery",
    "Fairley",
    "Farrow",
    "Fenwick",
    "Fisk",
    "Fowler",
    "Gannon",
    "Garth",
    "Gentry",
    "Gilmore",
    "Granger",
    "Hale",
    "Hanley",
    "Hargrove",
    "Hatch",
    "Hollis",
    "Hume",
    "Ingram",
    "Jessup",
    "Keller",
    "Kemp",
    "Kingsley",
    "Lachlan",
    "Larkin",
    "Lowell",
    "Mabry",
    "Marsh",
    "Maddox",
    "Merritt",
    "Nash",
    "Naylor",
    "Oakes",
    "Orr",
    "Pace",
    "Palmer",
    "Pruitt",
    "Quill",
    "Radley",
    "Raines",
    "Rook",
    "Sayer",
    "Shaw",
    "Sinclair",
    "Stroud",
    "Talbot",
    "Thatcher",
    "Tolliver",
    "Underhill",
    "Vance",
    "Wade",
    "Waller",
    "Whitlock",
    "Winslow",
    "Yates",
    "Zeller",
    "Ackerman",
    "Bishop",
    "Calhoun",
    "Dillard",
    "Easley",
    "Fontaine",
    "Gaines",
    "Haywood",
    "Irvine",
    "Jarrett",
    "Kincaid",
    "Lockhart",
    "Mercer",
    "Norwood",
    "Oswald",
    "Penn",
    "Rutledge",
    "Sterling",
    "Tillman",
    "Upshaw",
    "Vickers",
    "Whitaker",
    "Yardley",
    "Archer",
    "Blackwell",
    "Crane",
    "Doyle",
]
_STATES: Final = ("TX", "OH", "PA", "GA", "CA", "FL", "NC", "MI", "IL", "TN", "AL")

# Keys whose values are kept as they are: vocabulary, flags and calendar
# fields that carry no real record (enumerations, statuses, stat names).
_KEEP_KEYS: Final = frozenset(
    {
        "season",
        "seasonType",
        "week",
        "completed",
        "neutralSite",
        "conferenceGame",
        "startTimeTBD",
        "classification",
        "homeClassification",
        "awayClassification",
        "division",
        "homeAway",
        "provider",
        "poll",
        "isFinal",
        "rank",
        "category",
        "statName",
        "statType",
        "position",
        "competition",
        "format",
        "round",
        "roundName",
        "bracketSlot",
        "homeSeed",
        "awaySeed",
        "highlights",
        "dome",
        "grass",
        "countryCode",
        "timezone",
        "state",
        "homeState",
        "homeCountry",
        "year",
        "tierName",
        "products",
        "sharedPool",
        "resetAt",
        "patronLevel",
        "monthlyLimit",
        "remainingCalls",
        "usedCalls",
        "features",
        "playoff",
    }
)
_TEAM_NAME_KEYS: Final = frozenset({"team", "school", "homeTeam", "awayTeam"})
_TEAM_ID_KEYS: Final = frozenset(
    {"homeId", "awayId", "teamId", "homeTeamId", "awayTeamId"}
)
_CONFERENCE_KEYS: Final = frozenset({"conference", "homeConference", "awayConference"})
_POINT_KEYS: Final = {
    "homePoints": "home",
    "awayPoints": "away",
    "homeScore": "home",
    "awayScore": "away",
}
_NUMBER_TOKEN: Final = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SPREAD_STEP: Final = 0.5


def kind_of(name: str) -> str:
    """Return which endpoint a fixture called ``name`` came from.

    Names follow the recorder: ``games_teams_2025_week1`` is ``games_teams``.
    An unknown name gets the generic kind ``other``.
    """
    for prefix in (
        "games_teams",
        "games_players",
        "stats_season_advanced",
        "stats_player_season",
        "stats_season",
        "conferences",
        "rankings",
        "roster",
        "teams",
        "lines",
        "games",
        "info",
    ):
        if name == prefix or name.startswith(f"{prefix}_"):
            return prefix
    return "other"


def _number_of(value: JSONValue) -> int | float | None:
    """Return ``value`` if it is a JSON number (a bool is not), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


class Anonymizer:
    """Deterministic, seeded rewriter of recorded CFBD bodies.

    One instance keeps the real-to-fake mappings, so use the same one for every
    file of a recording: that is what keeps a team's name and id the same across
    files.
    """

    def __init__(self, seed: str = SEED) -> None:
        """Start with no mappings; ``seed`` selects the invented values."""
        self.seed = seed
        self._assigned: dict[tuple[str, str], str] = {}
        self._used: dict[str, set[str]] = {}
        self._reals: dict[str, set[str]] = {}
        self._unknown: set[str] = set()

    # -- hashing and mappings -------------------------------------------------

    def _h(self, *parts: object) -> int:
        """Return a stable integer from the seed and ``parts``."""
        raw = "\x1f".join([self.seed, *map(str, parts)]).encode()
        return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")

    def _u(self, *parts: object) -> float:
        """Return a stable number in ``[0, 1)`` from the seed and ``parts``."""
        return (self._h(*parts) % 10**9) / 10**9

    def _claim(
        self,
        category: str,
        real: str,
        make: Callable[[int], str],
        *,
        unique: bool = True,
    ) -> str:
        """Return the invented value for ``real``.

        Values are unique within ``category`` unless ``unique`` is false (for
        small pools such as first names, where repeats are normal).
        """
        key = (category, real)
        if key in self._assigned:
            return self._assigned[key]
        used = self._used.setdefault(category, set())
        attempt = 0
        while True:
            candidate = make(self._h(category, real, attempt))
            if not unique or candidate not in used:
                break
            attempt += 1
        used.add(candidate)
        self._assigned[key] = candidate
        self._reals.setdefault(category, set()).add(real)
        return candidate

    @staticmethod
    def _place(h: int) -> str:
        """Build an invented place name from a hash."""
        prefix = _PREFIXES[h % len(_PREFIXES)]
        ending = _ENDINGS[(h // len(_PREFIXES)) % len(_ENDINGS)]
        return f"{prefix}{ending}"

    def team_name(self, real: str) -> str:
        """Return the invented school name for ``real``."""

        def make(h: int) -> str:
            """Pick a place and a qualifier ("State", "Tech", ...)."""
            qualifier = _QUALIFIERS[(h >> 24) % len(_QUALIFIERS)]
            return qualifier.format(self._place(h))

        return self._claim("team", real, make)

    def team_id(self, real: int) -> int:
        """Return the invented team id for ``real`` (a six-digit number)."""
        return int(
            self._claim("team_id", str(real), lambda h: str(100_000 + h % 899_999))
        )

    def game_id(self, real: int) -> int:
        """Return the invented game id for ``real`` (nine digits)."""
        return int(
            self._claim(
                "game_id", str(real), lambda h: str(800_000_000 + h % 99_999_999)
            )
        )

    def conference(self, real: str) -> str:
        """Return the invented conference name for ``real``."""

        def make(h: int) -> str:
            """Name a conference after an invented place."""
            kind = ("Athletic", "Valley", "Collegiate", "Coast", "Plains")[
                (h >> 20) % 5
            ]
            return f"{self._place(h)} {kind}"

        return self._claim("conference", real, make)

    def venue(self, real: str) -> str:
        """Return the invented venue name for ``real``."""

        def make(h: int) -> str:
            """Name a stadium after an invented place."""
            kind = ("Stadium", "Field", "Bowl", "Park", "Coliseum")[(h >> 20) % 5]
            return f"{self._place(h)} {kind}"

        return self._claim("venue", real, make)

    def venue_id(self, real: int) -> int:
        """Return the invented venue id for ``real``."""
        return int(
            self._claim("venue_id", str(real), lambda h: str(70_000 + h % 899_999))
        )

    def city(self, real: str) -> str:
        """Return an invented city name for ``real``."""
        return self._claim("city", real, self._place)

    def event(self, real: str) -> str:
        """Return an invented bowl or event name for ``real``."""

        def make(h: int) -> str:
            """Name an event after an invented place."""
            return f"{self._place(h)} Bowl"

        return self._claim("event", real, make)

    def mascot(self, real: str) -> str:
        """Return an invented mascot for ``real``."""
        return self._claim(
            "mascot", real, lambda h: _MASCOTS[h % len(_MASCOTS)], unique=False
        )

    def player_id(self, real: str) -> str:
        """Return the invented player id for ``real`` (a string of digits)."""
        return self._claim(
            "player_id", real, lambda h: str(900_000_000 + h % 99_999_999)
        )

    def player_names(self, real_id: str) -> tuple[str, str]:
        """Return an invented ``(first, last)`` name for the player ``real_id``."""
        first = self._claim(
            "first",
            real_id,
            lambda h: _FIRST_NAMES[h % len(_FIRST_NAMES)],
            unique=False,
        )
        last = self._claim(
            "last",
            real_id,
            lambda h: _LAST_NAMES[(h >> 16) % len(_LAST_NAMES)],
            unique=False,
        )
        return first, last

    def _abbreviation(self, school: str) -> str:
        """Return a three or four letter code for an invented ``school``."""
        letters = "".join(w[0] for w in school.split()).upper()
        return (letters if len(letters) >= 3 else school[:4].upper())[:4]

    # -- numbers --------------------------------------------------------------

    def _factor(self, scope: str, path: str) -> float:
        """Return a multiplier near 1: a per-scope part and a per-field part."""
        return (1 + 0.15 * (2 * self._u("scope", scope) - 1)) * (
            1 + 0.04 * (2 * self._u("field", scope, path) - 1)
        )

    def _number(self, value: int | float, scope: str, path: str) -> int | float:
        """Nudge a number, keeping its type, its sign and the 0 to 1 range."""
        if isinstance(value, int):
            if abs(value) <= 1:
                return value
            return round(value * self._factor(scope, path))
        scaled = value * self._factor(scope, path)
        if 0 <= value <= 1:
            scaled = min(1.0, max(0.0, scaled))
        return scaled

    def _numeric_string(self, text: str, scope: str, path: str) -> str:
        """Nudge every number inside ``text`` ("12-20", "1,234", "4.2").

        All numbers in one string share a factor, so a "completions-attempts"
        pair keeps completions at or below attempts.
        """
        factor = self._factor(scope, path)

        def replace(match: re.Match[str]) -> str:
            """Scale one number token, keeping decimals and thousands commas."""
            token = match.group(0)
            number = float(token.replace(",", ""))
            decimals = len(token.split(".")[1]) if "." in token else 0
            scaled = number if number <= 1 and decimals == 0 else number * factor
            return (
                f"{scaled:,.{decimals}f}" if "," in token else f"{scaled:.{decimals}f}"
            )

        return _NUMBER_TOKEN.sub(replace, text)

    def fake_points(self, game_id: object, side: str, real: int) -> int:
        """Return the invented score for a side of a game, the same in every file."""
        delta = int(15 * self._u("points", game_id, side)) - 7
        return max(0, real + delta)

    def _time(self, text: str, game_id: object) -> str:
        """Shift a kickoff by up to 90 minutes, keeping the string format."""
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return text
        if moment.tzinfo is None or (moment.hour, moment.minute) == (0, 0):
            return text
        shift = int(13 * self._u("kickoff", game_id)) - 6
        moved = (moment + timedelta(minutes=15 * shift)).astimezone(UTC)
        return moved.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # -- the walk -------------------------------------------------------------

    def anonymize(self, name: str, payload: JSONValue) -> JSONValue:
        """Return a synthetic copy of the recorded body called ``name``."""
        kind = kind_of(name)
        if kind == "info":
            return payload
        if not isinstance(payload, list):
            return self._value(payload, kind, (), "root")
        rows: list[JSONValue] = []
        for item in payload:
            if isinstance(item, dict):
                rows.append(self._row(item, kind))
            else:
                rows.append(self._value(item, kind, (), "root"))
        if kind == "rankings":
            for row in rows:
                if isinstance(row, dict):
                    self._order_polls(row)
        return rows

    def _row(self, row: Record, kind: str) -> Record:
        """Anonymize one top-level record."""
        scope = str(
            row.get("playerId")
            or row.get("id")
            or row.get("team")
            or row.get("school")
            or row.get("name")
            or row.get("season")
        )
        if (
            kind == "conferences"
            and isinstance(row.get("name"), str)
            and isinstance(row.get("id"), int)
        ):
            return self._conference_row(row)
        if (
            kind == "teams"
            and isinstance(row.get("school"), str)
            and isinstance(row.get("id"), int)
        ):
            return self._team_row(row)
        if kind == "roster":
            return self._roster_row(row)
        out = self._dict(row, kind, (), scope, row)
        if kind == "games":
            self._fix_game(out)
        elif kind == "lines":
            self._fix_lines(out, row)
        elif kind == "games_teams":
            self._fix_box_score(out)
        return out

    def _dict(
        self,
        node: Record,
        kind: str,
        path: tuple[str, ...],
        scope: str,
        row: Record,
        skip: frozenset[str] = frozenset(),
    ) -> Record:
        """Anonymize ``node`` field by field.

        Keys in ``skip`` are copied as they are: the caller replaces them.
        """
        out: Record = {}
        for key, value in node.items():
            if key in skip:
                out[key] = value
            else:
                out[key] = self._field(key, value, node, kind, path, scope, row)
        return out

    def _value(
        self,
        value: JSONValue,
        kind: str,
        path: tuple[str, ...],
        scope: str,
        row: Record | None = None,
    ) -> JSONValue:
        """Anonymize a value that is not under a known key (list items, roots)."""
        if isinstance(value, dict):
            return self._dict(value, kind, path, scope, row if row is not None else {})
        if isinstance(value, list):
            return [self._value(v, kind, path, scope, row) for v in value]
        return value

    def _field(
        self,
        key: str,
        value: JSONValue,
        node: Record,
        kind: str,
        path: tuple[str, ...],
        scope: str,
        row: Record,
    ) -> JSONValue:
        """Return the anonymized value of ``node[key]``."""
        here = (*path, key)
        dotted = ".".join(here)
        if isinstance(value, dict):
            inner_scope = scope
            if "teamId" in value or key == "teams":
                inner_scope = scope
            if key == "playoff":
                return self._playoff(value)
            return self._dict(value, kind, here, inner_scope, row)
        if isinstance(value, list):
            return self._list(key, value, node, kind, here, scope, row)
        if value is None or isinstance(value, bool):
            return value
        if key in _TEAM_NAME_KEYS and isinstance(value, str):
            return self.team_name(value)
        if key in _CONFERENCE_KEYS and isinstance(value, str):
            return self.conference(value)
        if key in _TEAM_ID_KEYS and isinstance(value, int):
            return self.team_id(value)
        if key == "id":
            return self._id(value, kind)
        if key == "name" and "athletes" in path[-1:]:
            return self._athlete_name(value, node)
        if key == "name" and path[-1:] in {("categories",), ("types",)}:
            return value  # a stat category or type, not a person
        if key == "formattedSpread":
            return value  # rebuilt from the invented spread afterwards
        if key == "playerId" and isinstance(value, str):
            return self.player_id(value)
        if key == "player" and isinstance(value, str):
            return self._player_full_name(node.get("playerId"), value)
        if key == "venueId" and isinstance(value, int):
            return self.venue_id(value)
        if key == "venue" and isinstance(value, str):
            return self.venue(value)
        if key in {"notes", "bowlName"} and isinstance(value, str):
            return self.event(value)
        if key in _POINT_KEYS and isinstance(value, int) and kind in {"games", "lines"}:
            return self.fake_points(row.get("id"), _POINT_KEYS[key], value)
        if key == "points" and kind == "games_teams" and isinstance(value, int):
            side = str(node.get("homeAway", ""))
            return self.fake_points(row.get("id"), side, value)
        if key == "startDate" and isinstance(value, str):
            return self._time(value, row.get("id"))
        if key == "stat" and isinstance(value, str):
            return self._stat(value, node, scope, here)
        if key in _KEEP_KEYS or kind == "info":
            return value
        if isinstance(value, str):
            return self._unknown_string(dotted, value)
        number = _number_of(value)
        if number is not None:
            return self._number(number, scope, dotted)
        return value

    def _list(
        self,
        key: str,
        value: list[JSONValue],
        node: Record,
        kind: str,
        path: tuple[str, ...],
        scope: str,
        row: Record,
    ) -> JSONValue:
        """Anonymize a list: strings by key, objects and numbers recursively."""
        if key == "products":
            return value
        out: list[JSONValue] = []
        for index, item in enumerate(value):
            if isinstance(item, dict):
                inner_scope = scope
                if "team" in item and kind in {"games_teams", "games_players"}:
                    inner_scope = f"{scope}|{item.get('team')}"
                out.append(self._dict(item, kind, path, inner_scope, row))
            elif isinstance(item, list):
                out.append(self._list(key, item, node, kind, path, scope, row))
            elif isinstance(item, str):
                out.append(self._unknown_string(f"{'.'.join(path)}[{index}]", item))
            elif (number := _number_of(item)) is not None:
                out.append(self._number(number, scope, ".".join(path) + f"[{index}]"))
            else:
                out.append(item)
        return out

    def _id(self, value: JSONValue, kind: str) -> JSONValue:
        """Map an ``id`` by what it identifies in this endpoint."""
        if isinstance(value, str):
            return self.player_id(value)
        if isinstance(value, int) and not isinstance(value, bool):
            if kind in {"games", "lines", "games_teams", "games_players"}:
                return self.game_id(value)
            return self.team_id(value)
        return value

    def _athlete_name(self, value: JSONValue, node: Record) -> JSONValue:
        """Name an athlete in a box score after the athlete's invented id."""
        if not isinstance(value, str):
            return value
        real_id = node.get("id")
        self._reals.setdefault("player", set()).add(value)
        if isinstance(real_id, str):
            first, last = self.player_names(real_id)
            return f"{first} {last}"
        return self._unknown_string("athletes.name", value)

    def _player_full_name(self, real_id: JSONValue, real_name: str) -> str:
        """Name a player by the real id when the row has one."""
        self._reals.setdefault("player", set()).add(real_name)
        if isinstance(real_id, str):
            first, last = self.player_names(real_id)
            return f"{first} {last}"
        return self._unknown_string("player", real_name)

    def _unknown_string(self, path: str, value: str) -> str:
        """Replace a string in a field with no rule by a stable token."""
        if path not in self._unknown:
            logger.warning("No anonymizing rule for %s; hashing its values", path)
            self._unknown.add(path)
        if not value:
            return value
        return f"anon-{self._h('unknown', path, value) % 10**8:08d}"

    def _stat(self, text: str, node: Record, scope: str, path: tuple[str, ...]) -> str:
        """Nudge a stat value held as a string, in a box score or a player row."""
        category = str(node.get("category") or node.get("statType") or "")
        if category == "possessionTime" or re.fullmatch(r"\d+:\d{2}", text):
            minutes, _, seconds = text.partition(":")
            total = (int(minutes) * 60 + int(seconds)) * self._factor(scope, category)
            return f"{int(total) // 60}:{int(total) % 60:02d}"
        return self._numeric_string(text, scope, ".".join((*path, category)))

    # -- records with their own shape ----------------------------------------

    def _conference_row(self, row: Record) -> Record:
        """Rewrite one ``/conferences`` row."""
        name = self.conference(str(row["name"]))
        out = dict(row)
        out["id"] = int(
            self._claim("conf_id", str(row["id"]), lambda h: str(300 + h % 9000))
        )
        out["name"] = name
        out["shortName"] = name
        if row.get("abbreviation") is not None:
            out["abbreviation"] = self._abbreviation(name)
        return out

    def _team_row(self, row: Record) -> Record:
        """Rewrite one ``/teams`` row, keeping its optional parts optional."""
        real_school = str(row["school"])
        school = self.team_name(real_school)
        abbreviation = self._abbreviation(school)
        team_id = self.team_id(
            int(str(row["id"]))
        )  # id is an int: checked by the caller
        skip = frozenset(
            {"school", "id", "mascot", "abbreviation", "alternateNames", "color"}
            | {"alternateColor", "logos", "twitter", "location"}
        )
        out = self._dict(row, "teams", (), real_school, row, skip)
        out["school"] = school
        out["id"] = team_id
        if isinstance(row.get("mascot"), str):
            out["mascot"] = self.mascot(str(row["mascot"]))
        if row.get("abbreviation") is not None:
            out["abbreviation"] = abbreviation
        alternates = [abbreviation, school.replace("State", "St")]
        out["alternateNames"] = list(alternates)
        # A real alternate spelling that shows up in another file as a team name
        # must map to the invented alternate, so the parsers still match it.
        real_alternates = row.get("alternateNames")
        if isinstance(real_alternates, list):
            for index, alternate in enumerate(real_alternates):
                key = ("team", str(alternate))
                if isinstance(alternate, str) and key not in self._assigned:
                    self._assigned[key] = alternates[index % 2]
                    self._reals.setdefault("team", set()).add(alternate)
        for color in ("color", "alternateColor"):
            if isinstance(row.get(color), str):
                out[color] = f"#{self._h('color', school, color) % 0xFFFFFF:06x}"
        if isinstance(row.get("logos"), list):
            out["logos"] = [
                f"https://example.invalid/logos/{size}/{team_id}.png"
                for size in (500, 256, 128)
            ]
        if row.get("twitter") is not None:
            out["twitter"] = f"@{abbreviation}Football"
        location = row.get("location")
        if isinstance(location, dict):
            out["location"] = self._location(location, real_school)
        return out

    def _location(self, row: Record, scope: str) -> Record:
        """Rewrite a team's ``location`` (stadium) object."""
        skip = frozenset({"id", "name", "city", "zip", "latitude", "longitude"})
        out = self._dict(row, "teams", ("location",), scope, row, skip | {"elevation"})
        venue_id = row.get("id")
        if isinstance(venue_id, int):
            out["id"] = self.venue_id(venue_id)
        if row.get("name") is not None:
            out["name"] = self.venue(str(row["name"]))
        if row.get("city") is not None:
            out["city"] = self.city(str(row["city"]))
        if row.get("zip") is not None:
            out["zip"] = f"{self._h('zip', scope) % 90000 + 10000}"
        if row.get("latitude") is not None:
            out["latitude"] = round(28 + 18 * self._u("lat", scope), 6)
        if row.get("longitude") is not None:
            out["longitude"] = round(-122 + 48 * self._u("lon", scope), 6)
        if row.get("elevation") is not None:
            out["elevation"] = str(int(10 + 1500 * self._u("elev", scope)))
        return out

    def _roster_row(self, row: Record) -> Record:
        """Rewrite one ``/roster`` row; the name comes from the invented id."""
        real_id = row.get("id")
        scope = str(real_id or row.get("lastName"))
        skip = frozenset(
            {"id", "firstName", "lastName", "jersey", "height", "weight", "homeCity"}
            | {"homeLatitude", "homeLongitude", "homeCountyFIPS", "recruitIds"}
        )
        out = self._dict(row, "roster", (), scope, row, skip)
        if isinstance(real_id, str):
            first, last = self.player_names(real_id)
            out["id"] = self.player_id(real_id)
        else:
            # Some rows have no id; name them from their own real name instead.
            out["id"] = real_id
            first, last = self.player_names(scope)
        out["firstName"] = first
        out["lastName"] = last
        self._reals.setdefault("player", set()).add(
            f"{row.get('firstName')} {row.get('lastName')}"
        )
        if row.get("jersey") is not None:
            out["jersey"] = 1 + self._h("jersey", scope) % 99
        for key, spread in (("height", 2), ("weight", 12)):
            value = _number_of(row.get(key))
            if value is not None:
                shift = int((2 * spread + 1) * self._u(key, scope)) - spread
                out[key] = int(value) + shift
        if row.get("homeCity") is not None:
            out["homeCity"] = self.city(str(row["homeCity"]))
        if row.get("homeLatitude") is not None:
            out["homeLatitude"] = round(28 + 18 * self._u("hlat", scope), 6)
        if row.get("homeLongitude") is not None:
            out["homeLongitude"] = round(-122 + 48 * self._u("hlon", scope), 6)
        if row.get("homeCountyFIPS") is not None:
            out["homeCountyFIPS"] = f"{self._h('fips', scope) % 90000 + 10000}"
        recruits = row.get("recruitIds")
        if isinstance(recruits, list):
            out["recruitIds"] = [
                self._claim("recruit", str(r), lambda h: str(100_000 + h % 899_999))
                for r in recruits
            ]
        return out

    def _playoff(self, node: Record) -> Record:
        """Rewrite a ``playoff`` object; only the bowl name is a real name."""
        out = dict(node)
        if isinstance(node.get("bowlName"), str):
            out["bowlName"] = self.event(str(node["bowlName"]))
        return out

    # -- consistency fixes after the generic pass ----------------------------

    def _fix_game(self, game: Record) -> None:
        """Make line scores add up to the invented points of each side."""
        for side in ("home", "away"):
            points = game.get(f"{side}Points")
            scores = game.get(f"{side}LineScores")
            if (
                not isinstance(points, int)
                or not isinstance(scores, list)
                or not scores
            ):
                continue
            quarters = [max(0, int(q)) for q in scores if isinstance(q, int)]
            gap = points - sum(quarters)
            index = len(quarters) - 1
            while gap != 0 and index >= 0:
                step = max(gap, -quarters[index]) if gap < 0 else gap
                quarters[index] += step
                gap -= step
                index -= 1
            game[f"{side}LineScores"] = list(quarters)

    def _fix_lines(self, out: Record, real: Record) -> None:
        """Rebuild each line's spread, its text and its moneylines."""
        lines = out.get("lines")
        if not isinstance(lines, list):
            return
        home, away = str(out.get("homeTeam")), str(out.get("awayTeam"))
        for line in lines:
            if not isinstance(line, dict):
                continue
            scope = f"{real.get('id')}|{line.get('provider')}"
            for key in ("spread", "spreadOpen"):
                number = _number_of(line.get(key))
                if number is not None:
                    line[key] = self._spread(number, scope, key)
            for key in ("overUnder", "overUnderOpen"):
                number = _number_of(line.get(key))
                if number is not None:
                    jitter = 1 + 0.12 * (2 * self._u(scope, key) - 1)
                    line[key] = round(float(number) * jitter * 2) / 2
            for key in ("homeMoneyline", "awayMoneyline"):
                value = line.get(key)
                if isinstance(value, int):
                    magnitude = max(
                        100,
                        round(
                            abs(value) * (1 + 0.1 * (2 * self._u(scope, key) - 1)) / 5
                        )
                        * 5,
                    )
                    line[key] = magnitude if value > 0 else -magnitude
            spread, text = line.get("spread"), line.get("formattedSpread")
            spread_number = _number_of(spread)
            if spread_number is not None and isinstance(text, str):
                line["formattedSpread"] = self._formatted(
                    spread_number, text, home, away
                )
            elif isinstance(text, str):
                line["formattedSpread"] = (
                    text
                    if not re.search(r"[A-Za-z]{3}", text)
                    or text.lower() in {"even", "pk", "pick", "pickem"}
                    else self._unknown_string("lines.formattedSpread", text)
                )

    def _spread(self, value: int | float, scope: str, key: str) -> int | float:
        """Nudge a spread to the nearest half point, keeping its sign."""
        if value == 0:
            return value
        moved = value * (1 + 0.2 * (2 * self._u(scope, key) - 1))
        steps = max(1, round(abs(moved) / _SPREAD_STEP))
        result = steps * _SPREAD_STEP * (1 if value > 0 else -1)
        return (
            int(result)
            if float(result).is_integer() and isinstance(value, int)
            else result
        )

    @staticmethod
    def _formatted(spread: int | float, original: str, home: str, away: str) -> str:
        """Write ``formattedSpread`` for the invented spread, as the original did.

        The favored team gets the minus sign: the home team when the home-side
        spread is negative, the away team otherwise.
        """
        if spread == 0:
            return original if not re.search(r"\d", original) else f"{home} 0"
        number = abs(spread)
        style = ".1f" if re.search(r"\.0\b", original) else "g"
        shown = f"{number:{style}}"
        if spread < 0:
            return f"{home} -{shown}"
        return f"{away} -{shown}"

    def _fix_box_score(self, game: Record) -> None:
        """Keep a team's totals consistent: yards add up, turnovers add up."""
        teams = game.get("teams")
        if not isinstance(teams, list):
            return
        for team in teams:
            stats = team.get("stats") if isinstance(team, dict) else None
            if not isinstance(stats, list):
                continue
            by_name = {
                s["category"]: s
                for s in stats
                if isinstance(s, dict) and "category" in s
            }

            def number(
                name: str, by_name: dict[JSONValue, Record] = by_name
            ) -> int | None:
                """Return a stat as an int, or None when absent or not whole."""
                text = by_name.get(name, {}).get("stat")
                return int(text) if isinstance(text, str) and text.isdigit() else None

            rushing, passing = number("rushingYards"), number("netPassingYards")
            if rushing is not None and passing is not None and "totalYards" in by_name:
                by_name["totalYards"]["stat"] = str(rushing + passing)
            lost, picked = number("fumblesLost"), number("interceptions")
            if lost is not None and picked is not None and "turnovers" in by_name:
                by_name["turnovers"]["stat"] = str(lost + picked)

    def _order_polls(self, week: Record) -> None:
        """Keep each poll's points from rising as the rank gets worse."""
        polls = week.get("polls")
        if not isinstance(polls, list):
            return
        for poll in polls:
            ranks = poll.get("ranks") if isinstance(poll, dict) else None
            if not isinstance(ranks, list):
                continue
            ceiling: int | None = None
            for entry in sorted(
                (r for r in ranks if isinstance(r, dict)),
                key=lambda r: int(_number_of(r.get("rank")) or 0),
            ):
                points = entry.get("points")
                if isinstance(points, int):
                    if ceiling is not None:
                        points = min(points, ceiling)
                    entry["points"] = points
                    ceiling = points

    # -- the manifest and the leak check -------------------------------------

    def sanitize_survey(
        self, fields: Mapping[str, Mapping[str, object]]
    ) -> dict[str, dict[str, object]]:
        """Drop value lists from a survey except for vocabulary fields.

        A survey says which keys a response has, their types and how often they
        are null. Its short value lists are real figures, so they stay only for
        fields in ``_KEEP_KEYS`` (enumerations such as ``classification``).
        """
        clean: dict[str, dict[str, object]] = {}
        for path, info in fields.items():
            leaf = path.split(".")[-1].removesuffix("[]")
            item = dict(info)
            if leaf not in _KEEP_KEYS:
                item.pop("values", None)
            clean[path] = item
        return clean

    def assert_no_leaks(self, name: str, payload: JSONValue) -> None:
        """Raise if ``payload`` still holds a real name this instance replaced.

        Whole-string matches are checked for every category; team, venue and
        conference names are also looked for inside longer strings.
        """
        leaves: set[str] = set()

        def collect(node: JSONValue) -> None:
            """Gather every string value in ``node``."""
            if isinstance(node, str):
                leaves.add(node)
            elif isinstance(node, list):
                for child in node:
                    collect(child)
            elif isinstance(node, dict):
                for child in node.values():
                    collect(child)

        collect(payload)
        fake = {v for (category, _), v in self._assigned.items()}
        exact = {
            real: category
            for category, reals in self._reals.items()
            for real in reals
            if len(real) >= 4 and real not in fake
        }
        for leaf in leaves & exact.keys():
            msg = f"{name}: real {exact[leaf]} name {leaf!r} is still in the output"
            raise AnonymizationLeakError(msg)
        # Team, venue and event names are also searched for inside longer text
        # (a note or a formatted spread), in one pass over all strings.
        embedded = sorted(
            {
                real
                for category in ("team", "venue", "event")
                for real in self._reals.get(category, set())
                if len(real) >= 5 and real not in fake
            },
            key=len,
            reverse=True,
        )
        if embedded and leaves:
            pattern = re.compile(
                "(?<!\\w)(?:" + "|".join(re.escape(r) for r in embedded) + ")(?!\\w)"
            )
            found = pattern.search("\n".join(sorted(leaves)))
            if found is not None:
                msg = f"{name}: real name {found.group(0)!r} is still in the output"
                raise AnonymizationLeakError(msg)
