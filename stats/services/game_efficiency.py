"""Per-game efficiency stats from CFBD's advanced box score (#578).

``/game/box/advanced`` sends each team's play count, total PPA, success rate,
explosiveness and havoc rates for one game. A rate cannot be added across
games, so the sync stores the **counts** behind it as ``TeamGameStat`` rows and
the rate is worked out from the summed counts, exactly as yards per play is:

- ``team.off_plays`` and ``team.def_plays``: plays run and faced.
- ``team.off_total_ppa`` and ``team.def_total_ppa``: PPA added, summed.
- ``team.off_successful_plays`` / ``def_``: plays rated a success (rate x plays).
- ``team.off_successful_ppa`` / ``def_``: PPA on those plays (explosiveness x
  successful plays), so explosiveness stays "average PPA of a successful play".
- ``team.off_havoc_events`` (and ``_front_seven_``, ``_db_``) / ``def_``:
  havoc plays (rate x plays).

A team's defensive counts are its opponent's offensive numbers in that game,
so a game stores both sides for each team. Nothing here reads the database or
the network; the sync is in ``sync_game_advanced``.

The CFBD response shape below is written from the API's documentation and is
not yet checked against a recorded response (see docs/game-efficiency.md);
every field is read defensively, and a missing one only drops the stats that
need it.
"""

import math
from dataclasses import dataclass

from stats.services.cfbd_client import JSONValue
from stats.services.derived_team_stats import Expr, Ratio, Stored

ADVANCED_ENDPOINT = "/game/box/advanced"

# Count stat keys the advanced box score writes, per side of the ball.
PLAYS = ("team.off_plays", "team.def_plays")
TOTAL_PPA = ("team.off_total_ppa", "team.def_total_ppa")
SUCCESSFUL_PLAYS = ("team.off_successful_plays", "team.def_successful_plays")
SUCCESSFUL_PPA = ("team.off_successful_ppa", "team.def_successful_ppa")
HAVOC = (
    ("team.off_havoc_events", "team.def_havoc_events"),
    ("team.off_havoc_front_seven_events", "team.def_havoc_front_seven_events"),
    ("team.off_havoc_db_events", "team.def_havoc_db_events"),
)

EFFICIENCY_KEYS: frozenset[str] = frozenset(
    (
        *PLAYS,
        *TOTAL_PPA,
        *SUCCESSFUL_PLAYS,
        *SUCCESSFUL_PPA,
        *(key for pair in HAVOC for key in pair),
    )
)


def _rate(count: str, plays: str) -> Expr:
    """Return the ratio of two stored counts."""
    return Ratio(Stored(count), Stored(plays))


# Season-long rate stats that can be rebuilt from game counts. The as-of path
# evaluates these over summed counts, so filtered and as-of rankings can use a
# stat whose season value has no game-level source of its own.
GAME_RATE_EXPRESSIONS: dict[str, Expr] = {
    "team.off_ppa": _rate("team.off_total_ppa", "team.off_plays"),
    "team.def_ppa": _rate("team.def_total_ppa", "team.def_plays"),
    "team.off_success_rate": _rate("team.off_successful_plays", "team.off_plays"),
    "team.def_success_rate": _rate("team.def_successful_plays", "team.def_plays"),
    "team.off_explosiveness": _rate(
        "team.off_successful_ppa", "team.off_successful_plays"
    ),
    "team.def_explosiveness": _rate(
        "team.def_successful_ppa", "team.def_successful_plays"
    ),
    "team.off_havoc_total": _rate("team.off_havoc_events", "team.off_plays"),
    "team.def_havoc_total": _rate("team.def_havoc_events", "team.def_plays"),
    "team.off_havoc_front_seven": _rate(
        "team.off_havoc_front_seven_events", "team.off_plays"
    ),
    "team.def_havoc_front_seven": _rate(
        "team.def_havoc_front_seven_events", "team.def_plays"
    ),
    "team.off_havoc_db": _rate("team.off_havoc_db_events", "team.off_plays"),
    "team.def_havoc_db": _rate("team.def_havoc_db_events", "team.def_plays"),
}


@dataclass(frozen=True, slots=True)
class SideAdvanced:
    """One team's offensive numbers in one game, as CFBD reports them.

    A field is None when the response did not carry it. ``havoc`` holds the
    rates ``(total, front seven, defensive back)`` the team's **defense** created.
    """

    plays: float | None = None
    total_ppa: float | None = None
    success_rate: float | None = None
    explosiveness: float | None = None
    havoc: tuple[float | None, float | None, float | None] = (None, None, None)

    @property
    def successful_plays(self) -> float | None:
        """Return the number of successful plays, or None when unknown."""
        if self.plays is None or self.success_rate is None:
            return None
        return float(round(self.success_rate * self.plays))


def number(value: JSONValue) -> float | None:
    """Return ``value`` as a finite float, or None (bool, text and null are not)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _path(value: JSONValue, *keys: str) -> JSONValue:
    """Follow ``keys`` through nested objects; None when a step is missing."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _by_team(section: JSONValue) -> dict[str, dict[str, JSONValue]]:
    """Map team name to its entry in one list of the response's ``teams`` object."""
    found: dict[str, dict[str, JSONValue]] = {}
    for entry in section if isinstance(section, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("team"), str):
            found[str(entry["team"])] = entry
    return found


def parse_advanced_box(body: JSONValue) -> dict[str, SideAdvanced]:
    """Return each team's offensive numbers from one ``/game/box/advanced`` body.

    Keyed by the team name CFBD uses. A team with no play count is left out:
    every count is built on it.
    """
    teams = _path(body, "teams")
    ppa = _by_team(_path(teams, "ppa"))
    success = _by_team(_path(teams, "successRates"))
    explosive = _by_team(_path(teams, "explosiveness"))
    havoc = _by_team(_path(teams, "havoc"))
    sides: dict[str, SideAdvanced] = {}
    for name, entry in ppa.items():
        plays = number(entry.get("plays"))
        if plays is None or plays <= 0:
            continue
        total = number(_path(entry, "cumulative", "total"))
        per_play = number(_path(entry, "overall", "total"))
        if total is None and per_play is not None:
            total = per_play * plays
        rates = havoc.get(name, {})
        sides[name] = SideAdvanced(
            plays=plays,
            total_ppa=total,
            success_rate=number(_path(success.get(name), "overall", "total")),
            explosiveness=number(_path(explosive.get(name), "overall", "total")),
            havoc=(
                number(rates.get("total")),
                number(rates.get("frontSeven")),
                number(rates.get("db")),
            ),
        )
    return sides


def team_values(own: SideAdvanced, opponent: SideAdvanced) -> dict[str, float]:
    """Return the count stats to store for ``own`` in a game against ``opponent``.

    Offense is ``own``; defense is what ``opponent`` did on offense. Havoc
    ``own`` created is a rate over the plays ``opponent`` ran, and havoc
    ``opponent`` created is a rate over ``own``'s plays. A stat whose inputs are
    missing is left out rather than stored as zero.
    """
    values: dict[str, float] = {}
    for index, (side, other) in enumerate(((own, opponent), (opponent, own))):
        if side.plays is None:
            continue
        values[PLAYS[index]] = side.plays
        if side.total_ppa is not None:
            values[TOTAL_PPA[index]] = side.total_ppa
        successful = side.successful_plays
        if successful is not None:
            values[SUCCESSFUL_PLAYS[index]] = successful
            if side.explosiveness is not None:
                values[SUCCESSFUL_PPA[index]] = side.explosiveness * successful
        # ``side`` was the offense; ``other`` is the defense that created havoc.
        for pair, rate in zip(HAVOC, other.havoc, strict=True):
            if rate is not None:
                values[pair[index]] = float(round(rate * side.plays))
    return values
