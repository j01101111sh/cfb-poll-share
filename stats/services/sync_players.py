"""Sync players and season rosters from CFBD.

One request per season: ``/roster?year=``. Called without ``team``, CFBD returns
every roster, where the per-team form would cost one call for each of about 130
teams. ``Player`` holds identity and ``PlayerSeason`` holds the team, position,
jersey and class year for one season, so a transfer adds a row and the earlier
row is kept (nothing here deletes).

CFBD names the team by school, so rows are resolved to the season's
``TeamSeason`` by school name or alternate name (ADR 0005). A row whose team does
not resolve is skipped and counted, never guessed.
"""

import logging
from collections import Counter
from dataclasses import dataclass

from django.db import transaction

from core.services import features
from stats.models import Player, PlayerSeason, TeamSeason
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert, unique_by_key
from stats.services.sync_registry import (
    PLAYER_STATS_FEATURE,
    PLAYERS,
    TEAMS,
    SyncContext,
    SyncResult,
    registry,
)

logger = logging.getLogger(__name__)

ROSTER_ENDPOINT = "/roster"
# Freshman to senior; CFBD does not send a fifth year as 5.
MAX_CLASS_YEAR = 4


@dataclass(frozen=True, slots=True)
class RosterRecord:
    """One roster row from ``/roster``, already validated."""

    cfbd_id: str
    name: str
    team: str
    position: str
    jersey: int | None
    class_year: int | None


def _int(value: JSONValue) -> int | None:
    """Return ``value`` if it is a non-negative int (not a bool), else None."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _text(record: dict[str, JSONValue], key: str) -> str:
    """Return ``record[key]`` stripped if it is a string, else an empty string."""
    value = record.get(key)
    return value.strip() if isinstance(value, str) else ""


def _class_year(value: JSONValue) -> int | None:
    """Return the eligibility year (1 to 4), or None for anything else.

    Real ``/roster`` rows carry ``0`` and the season year (2025) in ``year`` as
    placeholders, which are not class years.
    """
    year = _int(value)
    return year if year is not None and 1 <= year <= MAX_CLASS_YEAR else None


def parse_roster(payload: JSONValue) -> list[RosterRecord]:
    """Return the usable rows of a ``/roster`` body.

    Rows without an id, a name or a team are skipped and counted. A player who
    appears twice for the same team keeps the first row.
    """
    if not isinstance(payload, list):
        logger.error("CFBD /roster returned %s, not a list", type(payload).__name__)
        return []
    rows: list[RosterRecord] = []
    skipped = 0
    for record in payload:
        if not isinstance(record, dict):
            skipped += 1
            continue
        raw_id = record.get("id")
        # CFBD sends ids as strings, but accept a bare integer too.
        cfbd_id = (
            str(raw_id)
            if isinstance(raw_id, int) and not isinstance(raw_id, bool)
            else _text(record, "id")
        )
        name = " ".join(
            part
            for part in (_text(record, "firstName"), _text(record, "lastName"))
            if part
        )
        team = _text(record, "team")
        if not cfbd_id or not name or not team:
            skipped += 1
            continue
        rows.append(
            RosterRecord(
                cfbd_id=cfbd_id,
                name=name,
                team=team,
                position=_text(record, "position")[:10],
                jersey=_int(record.get("jersey")),
                class_year=_class_year(record.get("year")),
            )
        )
    if skipped:
        logger.warning(
            "CFBD /roster: skipped %d rows without an id, name or team", skipped
        )
    return rows


def _team_season_ids(season: int) -> dict[str, int]:
    """Map lower-cased school and alternate names to this season's TeamSeason ids."""
    by_name: dict[str, int] = {}
    alternates: dict[str, int] = {}
    for pk, school, others in TeamSeason.objects.filter(season_id=season).values_list(
        "pk", "team__school", "team__alternate_names"
    ):
        by_name[school.lower()] = pk
        for other in others if isinstance(others, list) else []:
            if isinstance(other, str):
                alternates.setdefault(other.lower(), pk)
    # An official school name always beats another team's alternate name.
    return {**alternates, **by_name}


def _store(season: int, records: list[RosterRecord]) -> tuple[int, int]:
    """Upsert players and this season's roster rows; return (written, unresolved)."""
    teams = _team_season_ids(season)
    resolved = [r for r in records if r.team.lower() in teams]
    unresolved = Counter(r.team for r in records if r.team.lower() not in teams)
    for name, count in unresolved.items():
        logger.warning(
            "Roster team %r has no TeamSeason for %d; skipped %d players",
            name,
            season,
            count,
        )

    with transaction.atomic():
        players = unique_by_key(
            [Player(cfbd_id=r.cfbd_id, name=r.name) for r in resolved], ["cfbd_id"]
        )
        written = diff_upsert(
            Player.objects.filter(cfbd_id__in=[p.cfbd_id for p in players]),
            players,
            key_fields=["cfbd_id"],
            update_fields=["name"],
        ).written
        player_ids = dict(
            Player.objects.filter(cfbd_id__in=[p.cfbd_id for p in players]).values_list(
                "cfbd_id", "pk"
            )
        )
        rows = unique_by_key(
            [
                PlayerSeason(
                    player_id=player_ids[r.cfbd_id],
                    season_id=season,
                    team_season_id=teams[r.team.lower()],
                    position=r.position,
                    jersey=r.jersey,
                    class_year=r.class_year,
                )
                for r in resolved
            ],
            ["player_id", "season_id", "team_season_id"],
        )
        written += diff_upsert(
            PlayerSeason.objects.filter(season_id=season),
            rows,
            key_fields=["player", "season", "team_season"],
            update_fields=["position", "jersey", "class_year"],
        ).written
    return written, sum(unresolved.values())


def sync_players(context: SyncContext) -> SyncResult:
    """Sync players and rosters for ``context.season``.

    Costs one CFBD call. A run narrowed to one week skips the sync when the
    season's rosters are already stored, because rosters do not change week to
    week. Needs the season's ``TeamSeason`` rows, so ``teams`` runs first.
    """
    if not features.is_enabled(PLAYER_STATS_FEATURE):
        logger.info("Player stats are off; skipping the roster sync")
        return SyncResult()
    if (
        context.week is not None
        and PlayerSeason.objects.filter(season_id=context.season).exists()
    ):
        logger.info("Rosters for %d already synced; skipping", context.season)
        return SyncResult()

    records = parse_roster(
        context.client.get(ROSTER_ENDPOINT, {"year": context.season})
    )
    if not records:
        logger.error("CFBD /roster returned no players for %d", context.season)
        return SyncResult()
    written, unresolved = _store(context.season, records)
    if unresolved:
        logger.warning(
            "Skipped %d of %d roster rows with an unknown team",
            unresolved,
            len(records),
        )
    return SyncResult(rows_upserted=written)


registry.register(
    PLAYERS,
    sync_players,
    depends_on=[TEAMS],
    player_season_calls=1,
    player_week_calls=1,
)
