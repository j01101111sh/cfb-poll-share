"""Sync the AP, Coaches and CFP polls from CFBD's ``/rankings``.

One call per run. A whole-season run asks for the year only, which returns
every week of both season types; a run narrowed to a week asks for that week
of the regular season. Other polls CFBD lists (FCS, Division II and so on) are
ignored, and a poll with no usable ranks is never created, which is how CFP
rankings exist only for the weeks the committee published.

Each poll is pinned two ways (ADR 0005). ``first_seen_at`` is set once, when
the poll is first stored, and never rewritten. ``available_from`` is the
earliest kickoff of the week's games and is recomputed each run, because games
may sync after polls or move.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from django.db import transaction
from django.db.models import Min
from django.utils import timezone

from stats.models import (
    Game,
    Poll,
    PollEntry,
    PollType,
    Season,
    SeasonType,
    TeamSeason,
)
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert, unique_by_key
from stats.services.sync_games import _int
from stats.services.sync_registry import (
    GAMES,
    POLLS,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_teams import _records

logger = logging.getLogger(__name__)

RANKINGS_ENDPOINT = "/rankings"

_SEASON_TYPES = {s.value: s for s in SeasonType}


@dataclass(frozen=True, slots=True)
class RankRecord:
    """One ranked team, as ``/rankings`` names it."""

    rank: int
    team_id: int | None
    school: str
    points: int | None
    first_place_votes: int | None


@dataclass(frozen=True, slots=True)
class PollRecord:
    """One poll for one week, already validated."""

    season_type: SeasonType
    week: int
    poll_type: PollType
    ranks: tuple[RankRecord, ...]


def classify_poll(name: str) -> PollType | None:
    """Return the stored poll type for a CFBD poll name, or None to ignore it.

    CFBD names (recorded 2025): "AP Top 25", "Coaches Poll", "Playoff Committee
    Rankings". Lower-division polls say "FCS" or "Division" and are ignored.
    """
    lowered = name.lower()
    if "fcs" in lowered or "div" in lowered or "ncaa" in lowered:
        return None
    if lowered.startswith("ap ") or "ap top" in lowered:
        return PollType.AP
    if "coaches" in lowered:
        return PollType.COACHES
    if "playoff" in lowered or "cfp" in lowered:
        return PollType.CFP
    return None


def _parse_ranks(raw: JSONValue) -> list[RankRecord]:
    """Return the usable ranks of a poll; repeated teams keep their first rank."""
    ranks: list[RankRecord] = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        rank = _int(row.get("rank"))
        school = row.get("school")
        team_id = _int(row.get("teamId"))
        if (
            rank is None
            or rank < 1
            or (team_id is None and not isinstance(school, str))
        ):
            logger.warning("Skipping unusable ranking row %r", row.get("school"))
            continue
        ranks.append(
            RankRecord(
                rank=rank,
                team_id=team_id,
                school=school if isinstance(school, str) else "",
                points=_int(row.get("points")),
                first_place_votes=_int(row.get("firstPlaceVotes")),
            )
        )
    return ranks


def parse_polls(payload: JSONValue) -> list[PollRecord]:
    """Build poll records from a ``/rankings`` body.

    Polls of an unknown type, a week without a season type, and polls with no
    ranks are skipped. A repeated poll keeps its last copy.
    """
    polls: dict[tuple[SeasonType, int, PollType], PollRecord] = {}
    for week_row in _records(payload, RANKINGS_ENDPOINT):
        week = _int(week_row.get("week"))
        raw_type = week_row.get("seasonType")
        season_type = _SEASON_TYPES.get(raw_type) if isinstance(raw_type, str) else None
        raw_polls = week_row.get("polls")
        if week is None or week < 0 or season_type is None:
            logger.warning("Skipping rankings row with no week or season type")
            continue
        for raw in raw_polls if isinstance(raw_polls, list) else []:
            if not isinstance(raw, dict):
                continue
            name = raw.get("poll")
            poll_type = classify_poll(name) if isinstance(name, str) else None
            if poll_type is None:
                continue
            ranks = _parse_ranks(raw.get("ranks"))
            if not ranks:
                # Never create an empty poll (CFP weeks that were not published).
                logger.info(
                    "Skipping empty %s poll for %s week %d", name, season_type, week
                )
                continue
            polls[season_type, week, poll_type] = PollRecord(
                season_type, week, poll_type, tuple(ranks)
            )
    return list(polls.values())


def _team_season_ids(season: int) -> tuple[dict[int, int], dict[str, int]]:
    """Return ``TeamSeason`` ids by CFBD team id and by lowercase school name."""
    by_id: dict[int, int] = {}
    by_name: dict[str, int] = {}
    queryset = TeamSeason.objects.filter(season_id=season).select_related("team")
    for team_season in queryset:
        by_id[team_season.team.cfbd_id] = team_season.pk
        for alias in team_season.team.alternate_names:
            if isinstance(alias, str):
                by_name.setdefault(alias.lower(), team_season.pk)
    for team_season in queryset:
        by_name[team_season.team.school.lower()] = team_season.pk
    return by_id, by_name


def _first_kickoffs(season: int) -> dict[tuple[str, int], datetime]:
    """Return the earliest kickoff per ``(season type, week)`` of stored games."""
    rows = (
        Game.objects.filter(season_id=season, start_date__isnull=False)
        .values("season_type", "week")
        .annotate(first=Min("start_date"))
    )
    return {(row["season_type"], row["week"]): row["first"] for row in rows}


_PollKey = tuple[str, int, str]  # season type, week, poll type


def _season_polls(season: int) -> dict[_PollKey, Poll]:
    """Return the stored polls of ``season`` by their natural key."""
    return {
        (poll.season_type, poll.week, poll.poll_type): poll
        for poll in Poll.objects.filter(season_id=season)
    }


def _store_headers(
    season: int, records: list[PollRecord]
) -> tuple[list[Poll], set[int]]:
    """Create or re-pin the poll of each record; return them and the changed ids.

    ``first_seen_at`` of a stored poll is deliberately left alone.
    """
    kickoffs = _first_kickoffs(season)
    keys = [(r.season_type.value, r.week, r.poll_type.value) for r in records]
    stored = _season_polls(season)
    new = [key for key in keys if key not in stored]
    moved: list[Poll] = []
    for season_type, week, poll_type in keys:
        poll = stored.get((season_type, week, poll_type))
        available = kickoffs.get((season_type, week))
        if poll is not None and poll.available_from != available:
            poll.available_from = available
            moved.append(poll)
    if moved:
        Poll.objects.bulk_update(moved, ["available_from"])
    if new:
        now = timezone.now()
        Poll.objects.bulk_create(
            [
                Poll(
                    season_id=season,
                    season_type=season_type,
                    week=week,
                    poll_type=poll_type,
                    first_seen_at=now,
                    available_from=kickoffs.get((season_type, week)),
                )
                for season_type, week, poll_type in new
            ],
            ignore_conflicts=True,
        )
        stored = _season_polls(season)  # ignore_conflicts returns no ids
    changed = {poll.pk for poll in moved} | {stored[key].pk for key in new}
    return [stored[key] for key in keys], changed


def _store(context: SyncContext, records: list[PollRecord]) -> SyncResult:
    """Store the polls and entries, returning what changed."""
    year = context.season
    by_id, by_name = _team_season_ids(year)
    with transaction.atomic():
        Season.objects.get_or_create(year=year)
        polls, changed = _store_headers(year, records)
        entries: list[PollEntry] = []
        for poll, record in zip(polls, records, strict=True):
            for rank in record.ranks:
                team_season_id = (
                    by_id.get(rank.team_id) if rank.team_id is not None else None
                )
                if team_season_id is None:
                    team_season_id = by_name.get(rank.school.lower())
                if team_season_id is None:
                    logger.warning(
                        "No %d team season for ranked team %r (id %s); skipped",
                        year,
                        rank.school,
                        rank.team_id,
                    )
                    continue
                entries.append(
                    PollEntry(
                        poll=poll,
                        team_season_id=team_season_id,
                        rank=rank.rank,
                        points=rank.points,
                        first_place_votes=rank.first_place_votes,
                    )
                )
        entries = unique_by_key(entries, ["poll_id", "team_season_id"])
        counts = diff_upsert(
            PollEntry.objects.filter(poll__in=polls),
            entries,
            key_fields=["poll", "team_season"],
            update_fields=["rank", "points", "first_place_votes"],
        )
        stored = set(
            PollEntry.objects.filter(poll__in=polls).values_list(
                "poll_id", "team_season_id"
            )
        )
        dropped = {
            poll_id
            for poll_id, _ in stored - {(e.poll_id, e.team_season_id) for e in entries}
        }
        for poll in polls:
            if poll.pk in dropped:
                # Never deleted: a poll that lost a team is worth a human look.
                logger.warning("%s lists teams the feed no longer ranks", poll)
        written = counts.written + len(changed)
        changed |= {cast(PollEntry, entry).poll_id for entry in counts.changed}
        weeks = {poll.week for poll in polls if poll.pk in changed}
    return SyncResult(rows_upserted=written, weeks=frozenset(weeks))


def sync_polls(context: SyncContext) -> SyncResult:
    """Sync polls for ``context.season`` (and week, if narrowed).

    Costs 1 CFBD call per run: ``/rankings?year=`` for a whole season, or
    ``/rankings?year=&seasonType=regular&week=`` for one week. Rerunning
    against an unchanged source writes nothing.
    """
    if not TeamSeason.objects.filter(season_id=context.season).exists():
        logger.error("No teams stored for %d; sync teams first", context.season)
        return SyncResult()
    params: dict[str, int | str] = {"year": context.season}
    if context.week is not None:
        params |= {"seasonType": SeasonType.REGULAR.value, "week": context.week}
    records = parse_polls(context.client.get(RANKINGS_ENDPOINT, params))
    if not records:
        logger.warning("CFBD /rankings returned no polls for %d", context.season)
        return SyncResult()
    return _store(context, records)


registry.register(POLLS, sync_polls, depends_on=[GAMES])
