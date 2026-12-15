"""Sync player season stats from CFBD.

One request per run: ``/stats/player/season?year=``. Called without ``team``
it returns every player's figures, where the per-team form would cost one call
for each of about 130 teams. Each row is one ``(player, team, category,
statType)`` and carries its value as a string, such as ``"1,204"``.

Rows are matched to the ``PlayerSeason`` that the players sync stored, by CFBD
player id and team. A row with no such roster row is skipped and counted, never
guessed: the roster sync owns who a player is and where they played.

Values are stored as ``PlayerSeasonStat`` rows keyed to ``StatDefinition`` and
are latest-value snapshots (ADR 0005). A ``(category, statType)`` with no
definition is logged once per run, never dropped silently.
"""

import logging
import math
from dataclasses import dataclass

from core.services import features
from stats.models import PlayerSeason, PlayerSeasonStat, StatDefinition, StatEntity
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert, unique_by_key
from stats.services.sync_registry import (
    PLAYER_STATS_FEATURE,
    PLAYERS,
    SyncContext,
    SyncResult,
    registry,
)

logger = logging.getLogger(__name__)

PLAYER_SEASON_STATS = "player_season_stats"
ENDPOINT = "stats/player/season"


@dataclass(frozen=True, slots=True)
class StatRecord:
    """One usable row of ``/stats/player/season``."""

    player_id: str
    team: str
    field: str
    value: float


def _number(value: JSONValue) -> float | None:
    """Return a CFBD stat string or number as a finite float, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        # Large totals arrive with thousands separators ("1,204").
        value = value.replace(",", "").strip()
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _text(record: dict[str, JSONValue], key: str) -> str:
    """Return ``record[key]`` stripped if it is a string, else an empty string."""
    value = record.get(key)
    return value.strip() if isinstance(value, str) else ""


def parse_player_stats(payload: JSONValue) -> list[StatRecord]:
    """Return the usable rows of a ``/stats/player/season`` body.

    The source field is ``<category>/<statType>``. Rows without a player id,
    team, category, stat type or numeric value are skipped and counted.
    """
    if not isinstance(payload, list):
        logger.error(
            "CFBD %s returned %s, not a list", ENDPOINT, type(payload).__name__
        )
        return []
    records: list[StatRecord] = []
    skipped = 0
    for row in payload:
        if not isinstance(row, dict):
            skipped += 1
            continue
        raw_id = row.get("playerId")
        # CFBD sends ids as strings, but accept a bare integer too.
        player_id = (
            str(raw_id)
            if isinstance(raw_id, int) and not isinstance(raw_id, bool)
            else _text(row, "playerId")
        )
        team, category, stat_type = (
            _text(row, "team"),
            _text(row, "category"),
            _text(row, "statType"),
        )
        value = _number(row.get("stat"))
        if not (player_id and team and category and stat_type) or value is None:
            skipped += 1
            continue
        records.append(StatRecord(player_id, team, f"{category}/{stat_type}", value))
    if skipped:
        logger.warning("CFBD %s: skipped %d unusable rows", ENDPOINT, skipped)
    return records


def _player_season_ids(season: int) -> dict[tuple[str, str], int]:
    """Map ``(cfbd player id, lowercase team name)`` to ``PlayerSeason`` ids.

    Both the school name and its alternate names key a roster row, with an
    official name winning over another team's alternate name.
    """
    alternates: dict[tuple[str, str], int] = {}
    official: dict[tuple[str, str], int] = {}
    rows = PlayerSeason.objects.filter(season_id=season).values_list(
        "pk",
        "player__cfbd_id",
        "team_season__team__school",
        "team_season__team__alternate_names",
    )
    for pk, cfbd_id, school, others in rows:
        official[(cfbd_id, school.lower())] = pk
        for other in others if isinstance(others, list) else []:
            if isinstance(other, str):
                alternates.setdefault((cfbd_id, other.lower()), pk)
    return {**alternates, **official}


def _definitions() -> dict[str, StatDefinition]:
    """Map the source field to each live synced player stat."""
    return {
        d.source_field: d
        for d in StatDefinition.objects.filter(
            entity=StatEntity.PLAYER,
            source_endpoint=ENDPOINT,
            is_derived=False,
            deprecated=False,
        )
    }


def build_facts(season: int, records: list[StatRecord]) -> list[PlayerSeasonStat]:
    """Turn parsed rows into unsaved stat rows for ``season``.

    Rows for a player with no roster row that season are skipped and counted.
    Each source field with no definition is logged once. If the same stat
    repeats for one player season the first row wins.
    """
    player_seasons = _player_season_ids(season)
    definitions = _definitions()
    facts: list[PlayerSeasonStat] = []
    unknown: set[str] = set()
    unmatched = 0

    for record in records:
        definition = definitions.get(record.field)
        if definition is None:
            unknown.add(record.field)
            continue
        player_season_id = player_seasons.get((record.player_id, record.team.lower()))
        if player_season_id is None:
            unmatched += 1
            continue
        facts.append(
            PlayerSeasonStat(
                player_season_id=player_season_id,
                stat_definition=definition,
                value=record.value,
            )
        )
    if unknown:
        logger.warning(
            "CFBD %s has %d field(s) with no StatDefinition, not stored: %s",
            ENDPOINT,
            len(unknown),
            ", ".join(sorted(unknown)),
        )
    if unmatched:
        logger.warning(
            "CFBD %s: skipped %d stats for players with no %d roster row",
            ENDPOINT,
            unmatched,
            season,
        )
    return unique_by_key(facts, ["player_season_id", "stat_definition_id"])


def sync_player_season_stats(context: SyncContext) -> SyncResult:
    """Sync player season stats for ``context.season``.

    Costs one CFBD call per run, whatever the week: the figures are season to
    date, so each run refreshes them in place. Rerunning against an unchanged
    source writes nothing. Needs the season's roster, so ``players`` runs first.
    """
    if not features.is_enabled(PLAYER_STATS_FEATURE):
        logger.info("Player stats are off; skipping player season stats")
        return SyncResult()
    if not PlayerSeason.objects.filter(season_id=context.season).exists():
        logger.error("No players stored for %d; sync players first", context.season)
        return SyncResult()

    records = parse_player_stats(context.client.get(ENDPOINT, {"year": context.season}))
    facts = build_facts(context.season, records)
    if not facts:
        logger.error("CFBD returned no usable player stats for %d", context.season)
        return SyncResult()

    counts = diff_upsert(
        PlayerSeasonStat.objects.filter(player_season__season_id=context.season),
        facts,
        key_fields=["player_season", "stat_definition"],
        update_fields=["value"],
    )
    return SyncResult(rows_upserted=counts.written)


registry.register(
    PLAYER_SEASON_STATS,
    sync_player_season_stats,
    depends_on=[PLAYERS],
    player_season_calls=1,
    player_week_calls=1,
)
