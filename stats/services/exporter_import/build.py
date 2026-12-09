"""Write snapshot folders (manifest plus JSON bodies) from exporter CSVs."""

import json
import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from stats.services.cfbd_types import JSONValue
from stats.services.exporter_import import convert
from stats.services.exporter_import.datasets import Dataset
from stats.services.exporter_import.errors import ExporterImportError
from stats.services.exporter_import.reader import ExporterFile, ReadResult, Row
from stats.services.snapshot_source import MANIFEST_NAME

logger = logging.getLogger(__name__)

# Datasets that carry their own season column, and the column's name.
_DATED: dict[Dataset, str] = {
    Dataset.GAMES: "Season",
    Dataset.STATS_SEASON: "Season",
    Dataset.STATS_ADVANCED: "Season",
    Dataset.PLAYER_SEASON: "Season",
    Dataset.RANKINGS: "Season",
    Dataset.RATINGS_SP: "Year",
    Dataset.RATINGS_SRS: "Year",
    Dataset.RATINGS_ELO: "Year",
    Dataset.RATINGS_FPI: "Year",
}
# Datasets with no season column; they go to the one season chosen.
_UNDATED = frozenset({Dataset.TEAMS, Dataset.ROSTER})


@dataclass(slots=True)
class BuildResult:
    """The snapshot folders written, and what happened to the rows."""

    directories: list[Path] = field(default_factory=list)
    tally: convert.Tally = field(default_factory=convert.Tally)
    # Files read per dataset, for the report.
    files_per_dataset: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class _Snapshot:
    """Collects the bodies of one season and writes them with a manifest."""

    def __init__(self, season: int) -> None:
        """Start an empty snapshot for ``season``."""
        self.season = season
        self.files: dict[str, tuple[str, Mapping[str, str | int], JSONValue]] = {}

    def add(
        self,
        name: str,
        endpoint: str,
        params: Mapping[str, str | int],
        body: convert.Body,
    ) -> None:
        """Record one response body under file ``name``."""
        if body:
            self.files[name] = (endpoint, params, body)

    def write(self, directory: Path) -> None:
        """Write the manifest and one JSON file per body into ``directory``."""
        directory.mkdir(parents=True, exist_ok=True)
        listed: dict[str, JSONValue] = {}
        for name, (endpoint, params, body) in self.files.items():
            (directory / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")
            listed[name] = {"endpoint": endpoint, "params": dict(params)}
        manifest: dict[str, JSONValue] = {
            "season": self.season,
            "source": "cfbd-exporter-csv",
            "files": listed,
        }
        (directory / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")


def _seasons_in(files: Sequence[ExporterFile]) -> set[int]:
    """Return every season named by a dated dataset."""
    seasons: set[int] = set()
    for file in files:
        column = _DATED.get(file.dataset)
        if column is None:
            continue
        for row in file.rows:
            season = convert.season_of(row, column)
            if season is not None:
                seasons.add(season)
    return seasons


def choose_seasons(files: Sequence[ExporterFile], season: int | None) -> list[int]:
    """Return the seasons to build, oldest first.

    Without ``season``, every season in the data. Teams and rosters have no
    season column, so they need the data to name exactly one season, or
    ``season`` to say which.

    Raises:
        ExporterImportError: If no season can be determined.
    """
    found = _seasons_in(files)
    needs_season = any(file.dataset in _UNDATED for file in files)
    if season is not None:
        return [season]
    if needs_season and len(found) != 1:
        raise ExporterImportError(
            "The teams and roster CSVs name no season. Pass --season YEAR "
            "(the data holds "
            + (", ".join(map(str, sorted(found))) or "no season")
            + ")."
        )
    if not found:
        raise ExporterImportError("The CSVs name no season. Pass --season YEAR.")
    return sorted(found)


def _in_season(rows: list[Row], column: str, season: int) -> list[Row]:
    """Return the rows whose ``column`` holds ``season``."""
    return [row for row in rows if convert.season_of(row, column) == season]


def _build_season(
    season: int,
    files: Sequence[ExporterFile],
    facts: dict[int, convert.GameFacts],
    tally: convert.Tally,
) -> _Snapshot:
    """Convert every dataset for one season into a snapshot."""
    snapshot = _Snapshot(season)
    year = {"year": season}

    def rows(dataset: Dataset) -> list[Row]:
        """Return the rows of ``dataset`` for this season."""
        all_rows = convert.rows_of(files, dataset)
        column = _DATED.get(dataset)
        return _in_season(all_rows, column, season) if column is not None else all_rows

    snapshot.add(
        "conferences",
        "/conferences",
        {},
        convert.conferences_body(convert.rows_of(files, Dataset.CONFERENCES)),
    )
    snapshot.add("teams", "/teams", year, convert.teams_body(rows(Dataset.TEAMS)))
    game_rows = rows(Dataset.GAMES)
    by_type: dict[str, list[Row]] = defaultdict(list)
    for row in game_rows:
        by_type[row.get("seasontype", "")].append(row)
    for season_type, group in by_type.items():
        snapshot.add(
            f"games_{season_type}",
            "/games",
            {"year": season, "seasonType": season_type},
            convert.games_body(group),
        )
    mine = {key: value for key, value in facts.items() if value.season == season}
    for (_, season_type, week), body in convert.box_scores_by_week(
        convert.rows_of(files, Dataset.GAMES_TEAMS), mine, tally
    ).items():
        snapshot.add(
            f"games_teams_{season_type}_{week}",
            "/games/teams",
            {"year": season, "week": week, "seasonType": season_type},
            body,
        )
    ids = convert.player_ids(rows(Dataset.ROSTER), rows(Dataset.PLAYER_SEASON))
    for (_, season_type, week), body in convert.player_box_scores_by_week(
        convert.rows_of(files, Dataset.GAMES_PLAYERS), mine, ids, tally
    ).items():
        snapshot.add(
            f"games_players_{season_type}_{week}",
            "/games/players",
            {"year": season, "week": week, "seasonType": season_type},
            body,
        )
    snapshot.add(
        "stats_season",
        "stats/season",
        year,
        convert.season_stats_body(rows(Dataset.STATS_SEASON)),
    )
    advanced: convert.Body = []
    for file in files:
        if file.dataset is Dataset.STATS_ADVANCED:
            advanced.extend(
                convert.advanced_body(
                    ExporterFile(
                        file.name,
                        file.dataset,
                        file.headers,
                        tuple(_in_season(list(file.rows), "Season", season)),
                    )
                )
            )
    snapshot.add("stats_season_advanced", "stats/season/advanced", year, advanced)
    snapshot.add(
        "stats_player_season",
        "stats/player/season",
        year,
        convert.player_season_body(rows(Dataset.PLAYER_SEASON)),
    )
    snapshot.add("roster", "/roster", year, convert.roster_body(rows(Dataset.ROSTER)))
    team_ids = convert.team_ids_by_name(rows(Dataset.TEAMS), mine)
    snapshot.add(
        "rankings",
        "/rankings",
        year,
        convert.rankings_body(rows(Dataset.RANKINGS), team_ids, tally),
    )
    for (_, season_type), body in convert.lines_by_season_type(
        convert.rows_of(files, Dataset.LINES), mine, tally
    ).items():
        snapshot.add(
            f"lines_{season_type}",
            "/lines",
            {"year": season, "seasonType": season_type},
            body,
        )
    for dataset, (endpoint, _) in convert.RATING_FIELDS.items():
        snapshot.add(
            endpoint.strip("/").replace("/", "_"),
            endpoint,
            year,
            convert.ratings_body(dataset, rows(dataset)),
        )
    return snapshot


def build_snapshots(read: ReadResult, season: int | None, output: Path) -> BuildResult:
    """Convert recognised CSVs into one snapshot folder per season under ``output``.

    Raises:
        ExporterImportError: If any file was refused (the message lists them all),
            nothing was recognised, or no season can be determined. Nothing is
            written in those cases.
    """
    if read.problems:
        raise ExporterImportError("\n".join(read.problems))
    if not read.files:
        raise ExporterImportError("No exporter datasets were recognised")
    seasons = choose_seasons(read.files, season)
    result = BuildResult()
    for file in read.files:
        key = str(file.dataset)
        result.files_per_dataset[key] = result.files_per_dataset.get(key, 0) + 1
    facts = convert.game_facts(convert.rows_of(read.files, Dataset.GAMES))
    for chosen in seasons:
        snapshot = _build_season(chosen, read.files, facts, result.tally)
        if not snapshot.files:
            result.notes.append(f"Season {chosen}: no usable rows, skipped")
            continue
        directory = output / f"season-{chosen}"
        snapshot.write(directory)
        result.directories.append(directory)
        logger.info("Wrote a %d-request snapshot for %d", len(snapshot.files), chosen)
    if not result.directories:
        raise ExporterImportError("The CSVs held no usable rows")
    return result
