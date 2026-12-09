"""Rebuild the CFBD API response for each exporter dataset.

Every converter returns the JSON body the matching endpoint would have sent, so
the existing parsers read it unchanged. Where the CSV lacks something the API
had (team ids on box scores, a game's week on a betting line, athlete ids), the
gap is filled from another CSV when that is exact, and otherwise the row is
dropped and counted in ``Tally`` -- never guessed.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from stats.services.cfbd_types import JSONValue
from stats.services.exporter_import.coerce import (
    Fields,
    convert,
    shape,
    to_int,
    to_number,
)
from stats.services.exporter_import.datasets import Dataset, normalize
from stats.services.exporter_import.reader import ExporterFile, Row

type Body = list[JSONValue]

CONFERENCE_FIELDS: Final[Fields] = {
    "id": "i",
    "name": "s",
    "shortName": "s",
    "abbreviation": "s",
    "classification": "s",
    "memberCount": "i",
}
TEAM_FIELDS: Final[Fields] = {
    "id": "i",
    "school": "s",
    "mascot": "s",
    "abbreviation": "s",
    "alternateNames": "l",
    "conference": "s",
    "division": "s",
    "classification": "s",
    "color": "s",
    "alternateColor": "s",
    "logos": "l",
    "twitter": "s",
}
LOCATION_FIELDS: Final[Fields] = {
    "id": "i",
    "name": "s",
    "city": "s",
    "state": "s",
    "zip": "s",
    "countryCode": "s",
    "timezone": "s",
    "latitude": "f",
    "longitude": "f",
    "elevation": "s",
    "capacity": "i",
    "constructionYear": "i",
    "grass": "b",
    "dome": "b",
}
GAME_FIELDS: Final[Fields] = {
    "id": "i",
    "season": "i",
    "week": "i",
    "seasonType": "s",
    "startDate": "s",
    "startTimeTBD": "b",
    "completed": "b",
    "neutralSite": "b",
    "conferenceGame": "b",
    "attendance": "i",
    "venueId": "i",
    "venue": "s",
    **{
        f"{side}{name}": code
        for side in ("home", "away")
        for name, code in {
            "Id": "i",
            "Team": "s",
            "Classification": "s",
            "Conference": "s",
            "Points": "i",
            "LineScores": "l",
            "PostgameWinProbability": "f",
            "PregameElo": "i",
            "PostgameElo": "i",
        }.items()
    },
    "excitementIndex": "f",
    "highlights": "s",
    "notes": "s",
}
ROSTER_FIELDS: Final[Fields] = {
    "id": "s",
    "firstName": "s",
    "lastName": "s",
    "team": "s",
    "weight": "i",
    "height": "i",
    "jersey": "i",
    "year": "i",
    "position": "s",
    "homeCity": "s",
    "homeState": "s",
    "homeCountry": "s",
    "homeLatitude": "f",
    "homeLongitude": "f",
    "homeCountyFIPS": "s",
    "recruitIds": "l",
}
PLAYER_SEASON_FIELDS: Final[Fields] = {
    "season": "i",
    "playerId": "s",
    "player": "s",
    "position": "s",
    "team": "s",
    "conference": "s",
    "category": "s",
    "statType": "s",
    "stat": "s",
}
LINE_FIELDS: Final[Fields] = {
    "provider": "s",
    "spread": "f",
    "formattedSpread": "s",
    "spreadOpen": "f",
    "overUnder": "f",
    "overUnderOpen": "f",
    "homeMoneyline": "i",
    "awayMoneyline": "i",
}
# API key -> exporter column, where the exporter renamed it.
_LINE_COLUMNS: Final = {
    "provider": "LineProvider",
    "spreadOpen": "OpeningSpread",
    "overUnderOpen": "OpeningOverUnder",
}
RATING_FIELDS: Final[dict[Dataset, tuple[str, Fields]]] = {
    Dataset.RATINGS_SP: ("/ratings/sp", {"rating": "f", "ranking": "i"}),
    Dataset.RATINGS_SRS: (
        "/ratings/srs",
        {"division": "s", "rating": "f", "ranking": "i"},
    ),
    Dataset.RATINGS_ELO: ("/ratings/elo", {"elo": "i"}),
    Dataset.RATINGS_FPI: ("/ratings/fpi", {"fpi": "f"}),
}
_ADVANCED_SIDES: Final = ("offense", "defense")


@dataclass(slots=True)
class Tally:
    """Rows converted and rows dropped, by reason, for the report."""

    converted: Counter[str] = field(default_factory=Counter)
    dropped: Counter[str] = field(default_factory=Counter)

    def drop(self, reason: str, count: int = 1) -> None:
        """Count rows dropped for ``reason``."""
        self.dropped[reason] += count


@dataclass(frozen=True, slots=True)
class GameFacts:
    """What the games CSV says about one game, for the datasets that lack it."""

    season: int
    week: int
    season_type: str
    home_id: int | None
    away_id: int | None
    home: str
    away: str
    start_date: str | None


def _field(row: Row, name: str) -> str:
    """Return a column's text by its normalised name, or an empty string."""
    return row.get(normalize(name), "")


def rows_of(files: Iterable[ExporterFile], dataset: Dataset) -> list[Row]:
    """Return every row of every file holding ``dataset``."""
    return [row for file in files if file.dataset is dataset for row in file.rows]


def season_of(row: Row, column: str) -> int | None:
    """Return the season in ``column`` of a row, or None."""
    return to_int(_field(row, column))


def conferences_body(rows: list[Row]) -> Body:
    """Rebuild a ``/conferences`` body."""
    return [dict(shape(row, CONFERENCE_FIELDS)) for row in rows]


def teams_body(rows: list[Row]) -> Body:
    """Rebuild a ``/teams`` body, nesting the ``Location ...`` columns."""
    body: Body = []
    for row in rows:
        team = shape(row, TEAM_FIELDS)
        team["location"] = shape(row, LOCATION_FIELDS, prefix="location")
        body.append(team)
    return body


def games_body(rows: list[Row]) -> Body:
    """Rebuild a ``/games`` body. The ``Playoff ...`` columns are not read."""
    return [dict(shape(row, GAME_FIELDS)) for row in rows]


def game_facts(rows: list[Row]) -> dict[int, GameFacts]:
    """Index the games CSV rows by game id."""
    facts: dict[int, GameFacts] = {}
    for row in rows:
        game_id = to_int(_field(row, "Id"))
        season = to_int(_field(row, "Season"))
        week = to_int(_field(row, "Week"))
        season_type = _field(row, "SeasonType")
        if game_id is None or season is None or week is None or not season_type:
            continue
        facts[game_id] = GameFacts(
            season,
            week,
            season_type,
            to_int(_field(row, "HomeId")),
            to_int(_field(row, "AwayId")),
            _field(row, "HomeTeam"),
            _field(row, "AwayTeam"),
            _field(row, "StartDate") or None,
        )
    return facts


def _team_id(facts: GameFacts, home_away: str) -> int | None:
    """Return the team id on the ``home`` or ``away`` side of a game."""
    return facts.home_id if home_away.lower() == "home" else facts.away_id


def box_scores_by_week(
    rows: list[Row], facts: dict[int, GameFacts], tally: Tally
) -> dict[tuple[int, str, int], Body]:
    """Rebuild ``/games/teams`` bodies, one per (season, season type, week).

    The CSV has one row per game, team and statistic, and no team id. The id
    comes from the games CSV by home or away side; a game that CSV does not hold
    cannot be placed in a week, so its rows are dropped.
    """
    games: dict[int, dict[str, dict[str, JSONValue]]] = defaultdict(dict)
    for row in rows:
        game_id = to_int(_field(row, "Game Id"))
        side = _field(row, "HomeAway").lower()
        known = facts.get(game_id) if game_id is not None else None
        if game_id is None or known is None or side not in {"home", "away"}:
            tally.drop("box score rows for a game not in the games CSV")
            continue
        team = games[game_id].setdefault(
            side,
            {
                "teamId": _team_id(known, side),
                "team": _field(row, "Team"),
                "conference": _field(row, "Conference") or None,
                "homeAway": side,
                "points": to_int(_field(row, "Points")),
                "stats": [],
            },
        )
        stats = team["stats"]
        if isinstance(stats, list):
            stats.append(
                {"category": _field(row, "Stat Category"), "stat": _field(row, "Stat")}
            )
        tally.converted["box score rows"] += 1
    bodies: dict[tuple[int, str, int], Body] = defaultdict(list)
    for game_id, sides in games.items():
        known = facts[game_id]
        bodies[known.season, known.season_type, known.week].append(
            {"id": game_id, "teams": list(sides.values())}
        )
    return bodies


def player_ids(
    roster: list[Row], player_season: list[Row]
) -> dict[tuple[str, str], str]:
    """Map (team, player name), lower-cased, to a player id when that is unique.

    The box-score CSV names athletes without ids. A name that two different ids
    share on one team is left out, so those rows are dropped, not guessed.
    """
    seen: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in roster:
        name = f"{_field(row, 'FirstName')} {_field(row, 'LastName')}".strip()
        if _field(row, "Id") and name:
            seen[_field(row, "Team").lower(), name.lower()].add(_field(row, "Id"))
    for row in player_season:
        if _field(row, "PlayerId") and _field(row, "Player"):
            key = (_field(row, "Team").lower(), _field(row, "Player").lower())
            seen[key].add(_field(row, "PlayerId"))
    return {key: next(iter(ids)) for key, ids in seen.items() if len(ids) == 1}


def player_box_scores_by_week(
    rows: list[Row],
    facts: dict[int, GameFacts],
    ids: dict[tuple[str, str], str],
    tally: Tally,
) -> dict[tuple[int, str, int], Body]:
    """Rebuild ``/games/players`` bodies, one per (season, season type, week).

    Rows whose athlete has no unique id in the roster or player season CSVs are
    dropped and counted.
    """
    games: dict[int, dict[str, dict[str, JSONValue]]] = defaultdict(dict)
    types: dict[tuple[int, str, str, str], list[JSONValue]] = {}
    for row in rows:
        game_id = to_int(_field(row, "Game Id"))
        side = _field(row, "HomeAway").lower()
        known = facts.get(game_id) if game_id is not None else None
        if game_id is None or known is None or side not in {"home", "away"}:
            tally.drop("player box score rows for a game not in the games CSV")
            continue
        team_name, athlete = _field(row, "Team"), _field(row, "Athlete")
        player_id = ids.get((team_name.lower(), athlete.lower()))
        if player_id is None:
            tally.drop("player box score rows with no unique athlete id")
            continue
        team = games[game_id].setdefault(
            side,
            {
                "team": team_name,
                "conference": _field(row, "Conference") or None,
                "homeAway": side,
                "points": to_int(_field(row, "Points")),
                "categories": [],
            },
        )
        category, stat_type = _field(row, "Stat Category"), _field(row, "Stat Type")
        key = (game_id, side, category, stat_type)
        athletes = types.get(key)
        if athletes is None:
            athletes = []
            types[key] = athletes
            categories = team["categories"]
            if isinstance(categories, list):
                holder = next(
                    (
                        item
                        for item in categories
                        if isinstance(item, dict) and item["name"] == category
                    ),
                    None,
                )
                if holder is None:
                    holder = dict[str, JSONValue](name=category, types=[])
                    categories.append(holder)
                holder_types = holder["types"]
                if isinstance(holder_types, list):
                    holder_types.append({"name": stat_type, "athletes": athletes})
        athletes.append({"id": player_id, "name": athlete, "stat": _field(row, "Stat")})
        tally.converted["player box score rows"] += 1
    bodies: dict[tuple[int, str, int], Body] = defaultdict(list)
    for game_id, sides in games.items():
        known = facts[game_id]
        bodies[known.season, known.season_type, known.week].append(
            {"id": game_id, "teams": list(sides.values())}
        )
    return bodies


def season_stats_body(rows: list[Row]) -> Body:
    """Rebuild a ``/stats/season`` body (one row per team and statistic)."""
    body: Body = []
    for row in rows:
        body.append(
            {
                "season": to_int(_field(row, "Season")),
                "team": _field(row, "Team"),
                "conference": _field(row, "Conference") or None,
                "statName": _field(row, "StatName"),
                "statValue": to_number(_field(row, "StatValue")),
            }
        )
    return body


def _lower_first(word: str) -> str:
    """Return ``word`` with only its first letter lower-cased (``TotalPPA`` stays)."""
    return word[:1].lower() + word[1:]


def advanced_body(file: ExporterFile) -> Body:
    """Rebuild a ``/stats/season/advanced`` body from flattened columns.

    ``Offense FieldPosition AverageStart`` becomes
    ``offense.fieldPosition.averageStart``. A column that is not an offense or
    defense metric is ignored.
    """
    paths: list[tuple[str, list[str]]] = []
    for header in file.headers:
        parts = [_lower_first(part) for part in re.split(r"[\s._]+", header) if part]
        if len(parts) > 1 and parts[0] in _ADVANCED_SIDES:
            paths.append((normalize(header), parts))
    body: Body = []
    for row in file.rows:
        record: dict[str, JSONValue] = {
            "season": to_int(_field(row, "Season")),
            "team": _field(row, "Team"),
            "conference": _field(row, "Conference") or None,
        }
        for key, parts in paths:
            node = record
            for part in parts[:-1]:
                child = node.setdefault(part, {})
                if not isinstance(child, dict):
                    break
                node = child
            else:
                node[parts[-1]] = to_number(row.get(key, ""))
        body.append(record)
    return body


def player_season_body(rows: list[Row]) -> Body:
    """Rebuild a ``/stats/player/season`` body."""
    return [dict(shape(row, PLAYER_SEASON_FIELDS)) for row in rows]


def roster_body(rows: list[Row]) -> Body:
    """Rebuild a ``/roster`` body."""
    return [dict(shape(row, ROSTER_FIELDS)) for row in rows]


def team_ids_by_name(teams: list[Row], games: dict[int, GameFacts]) -> dict[str, int]:
    """Map school name (lower-cased) to team id, from the teams and games CSVs."""
    ids: dict[str, int] = {}
    for facts in games.values():
        if facts.home_id is not None:
            ids[facts.home.lower()] = facts.home_id
        if facts.away_id is not None:
            ids[facts.away.lower()] = facts.away_id
    for row in teams:
        team_id = to_int(_field(row, "Id"))
        if team_id is not None and _field(row, "School"):
            ids[_field(row, "School").lower()] = team_id
    return ids


def rankings_body(rows: list[Row], ids: dict[str, int], tally: Tally) -> Body:
    """Rebuild a ``/rankings`` body: one entry per week, polls nested inside.

    A school with no known team id is kept with a null id, which the poll sync
    skips, and is counted.
    """
    weeks: dict[tuple[int | None, str, int | None], dict[str, list[JSONValue]]] = (
        defaultdict(lambda: defaultdict(list))
    )
    for row in rows:
        key = (
            to_int(_field(row, "Season")),
            _field(row, "SeasonType"),
            to_int(_field(row, "Week")),
        )
        school = _field(row, "School")
        team_id = ids.get(school.lower())
        if team_id is None:
            tally.drop("poll ranks for a school with no team id")
        weeks[key][_field(row, "Poll")].append(
            {
                "rank": to_int(_field(row, "Rank")),
                "teamId": team_id,
                "school": school,
                "conference": _field(row, "Conference") or None,
                "firstPlaceVotes": to_int(_field(row, "FirstPlaceVotes")),
                "points": to_int(_field(row, "Points")),
            }
        )
        tally.converted["poll ranks"] += 1
    body: Body = []
    for (season, season_type, week), polls in weeks.items():
        body.append(
            {
                "season": season,
                "seasonType": season_type,
                "week": week,
                "polls": [
                    {"poll": name, "isFinal": None, "ranks": ranks}
                    for name, ranks in polls.items()
                ],
            }
        )
    return body


def lines_by_season_type(
    rows: list[Row], facts: dict[int, GameFacts], tally: Tally
) -> dict[tuple[int, str], Body]:
    """Rebuild ``/lines`` bodies, one per (season, season type).

    A betting row has no season, week or ids. They come from the games CSV by
    game id; a game that CSV does not hold is dropped and counted.
    """
    games: dict[int, dict[str, JSONValue]] = {}
    for row in rows:
        game_id = to_int(_field(row, "Id"))
        known = facts.get(game_id) if game_id is not None else None
        if game_id is None or known is None:
            tally.drop("betting lines for a game not in the games CSV")
            continue
        game = games.setdefault(
            game_id,
            {
                "id": game_id,
                "season": known.season,
                "seasonType": known.season_type,
                "week": known.week,
                "startDate": known.start_date,
                "homeTeamId": known.home_id,
                "homeTeam": _field(row, "HomeTeam"),
                "homeScore": to_int(_field(row, "HomeScore")),
                "awayTeamId": known.away_id,
                "awayTeam": _field(row, "AwayTeam"),
                "awayScore": to_int(_field(row, "AwayScore")),
                "lines": [],
            },
        )
        entry = {
            key: convert(_field(row, _LINE_COLUMNS.get(key, key)), code)
            for key, code in LINE_FIELDS.items()
        }
        lines = game["lines"]
        if isinstance(lines, list):
            lines.append(entry)
        tally.converted["betting lines"] += 1
    bodies: dict[tuple[int, str], Body] = defaultdict(list)
    for game_id, game in games.items():
        known = facts[game_id]
        bodies[known.season, known.season_type].append(game)
    return bodies


def ratings_body(dataset: Dataset, rows: list[Row]) -> Body:
    """Rebuild a ``/ratings/<system>`` body (the columns the rating sync reads)."""
    _, fields = RATING_FIELDS[dataset]
    body: Body = []
    for row in rows:
        record: dict[str, JSONValue] = {
            "year": to_int(_field(row, "Year")),
            "team": _field(row, "Team"),
            "conference": _field(row, "Conference") or None,
        }
        record.update(shape(row, fields))
        body.append(record)
    return body
