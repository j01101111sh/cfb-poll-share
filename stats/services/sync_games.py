"""Sync games, with UTC kickoffs, from CFBD's ``/games``.

One call per season type: a full-season run asks for the regular season and
the postseason (2 calls), a run narrowed to a week asks for that week of the
regular season (1 call). Every game links both sides to a ``TeamSeason``.
Opponents outside FBS and FCS get one created here with classification
``other``, because ``/teams`` never lists them.

Kickoff moves are kept as ``KickoffChange`` rows and announced on
``stats.signals.kickoff_changed`` once the transaction commits. A stored,
unfinished game that the feed no longer returns is flagged
``missing_from_feed``, and a game CFBD lists as finished but with no score
for either side is flagged ``cancelled``; E8-06 acts on both flags.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from django.db import transaction
from django.utils import timezone

from stats.models import (
    Classification,
    Conference,
    Game,
    KickoffChange,
    Season,
    SeasonType,
    Team,
    TeamSeason,
)
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert
from stats.services.sync_registry import (
    GAMES,
    TEAMS,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_teams import _records
from stats.signals import kickoff_changed

logger = logging.getLogger(__name__)

GAMES_ENDPOINT = "/games"

_CLASSIFICATIONS: dict[str, Classification] = {
    "fbs": Classification.FBS,
    "fcs": Classification.FCS,
}

_UPDATE_FIELDS = [
    "season",
    "week",
    "season_type",
    "start_date",
    "start_time_tbd",
    "neutral_site",
    "conference_game",
    "home_team_season",
    "away_team_season",
    "home_points",
    "away_points",
    "completed",
    "cancelled",
    "missing_from_feed",
]


@dataclass(frozen=True, slots=True)
class SideRecord:
    """One team of a game, as the ``/games`` row names it."""

    team_id: int
    school: str
    conference: str
    classification: Classification
    points: int | None


@dataclass(frozen=True, slots=True)
class GameRecord:
    """One game from ``/games``, already validated."""

    cfbd_id: int
    week: int
    season_type: SeasonType
    start_date: datetime | None
    start_time_tbd: bool
    neutral_site: bool
    conference_game: bool
    completed: bool
    cancelled: bool
    home: SideRecord
    away: SideRecord


def _int(value: JSONValue) -> int | None:
    """Return ``value`` if it is a real integer (not a bool), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_start_date(value: JSONValue) -> datetime | None:
    """Return an aware UTC datetime for an ISO 8601 string, else None.

    A string with no offset is taken to be UTC, as CFBD documents.
    """
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _side(record: dict[str, JSONValue], prefix: str) -> SideRecord | None:
    """Return the ``home`` or ``away`` side of a row, or None if it has no team."""
    team_id = _int(record.get(f"{prefix}Id"))
    school = record.get(f"{prefix}Team")
    if team_id is None or not isinstance(school, str) or not school:
        return None
    conference = record.get(f"{prefix}Conference")
    division = record.get(f"{prefix}Classification")
    return SideRecord(
        team_id=team_id,
        school=school,
        conference=conference if isinstance(conference, str) else "",
        classification=_CLASSIFICATIONS.get(
            division.lower() if isinstance(division, str) else "",
            Classification.OTHER,
        ),
        points=_int(record.get(f"{prefix}Points")),
    )


def _is_cancelled(completed: bool, home: SideRecord, away: SideRecord) -> bool:
    """Return whether a game CFBD lists as finished was never played.

    ``/games`` has no ``status`` field. In the 2025 recording a game that was
    not played comes as ``completed: true`` with no points for either side;
    a missing score on one side only (a forfeit, say) is not treated as
    cancelled.
    """
    return completed and home.points is None and away.points is None


def parse_games(payload: JSONValue, season_type: SeasonType) -> list[GameRecord]:
    """Build game records from a ``/games`` body.

    Rows without an id, a week or both teams are skipped and logged. A repeated
    id keeps its last row.
    """
    games: dict[int, GameRecord] = {}
    for record in _records(payload, GAMES_ENDPOINT):
        cfbd_id, week = _int(record.get("id")), _int(record.get("week"))
        completed = record.get("completed") is True
        home, away = _side(record, "home"), _side(record, "away")
        if cfbd_id is None or week is None or week < 0 or home is None or away is None:
            logger.warning(
                "Skipping game row %r without id, week or both teams", cfbd_id
            )
            continue
        games[cfbd_id] = GameRecord(
            cfbd_id=cfbd_id,
            week=week,
            season_type=season_type,
            start_date=parse_start_date(record.get("startDate")),
            start_time_tbd=record.get("startTimeTBD") is True,
            neutral_site=record.get("neutralSite") is True,
            conference_game=record.get("conferenceGame") is True,
            completed=completed,
            cancelled=_is_cancelled(completed, home, away),
            home=home,
            away=away,
        )
    return list(games.values())


def _resolve_team_seasons(
    season_year: int, records: list[GameRecord]
) -> dict[int, int]:
    """Return ``{team cfbd id: TeamSeason pk}`` for every side, creating gaps.

    A team the teams sync did not store (FCS or lower divisions that CFBD did
    not list, or a game synced before its teams) gets a ``Team`` and a
    ``TeamSeason`` built from the ``/games`` row. Existing rows are never edited.
    """
    sides = {s.team_id: s for r in records for s in (r.home, r.away)}
    stored: dict[int, int] = dict(
        TeamSeason.objects.filter(
            season_id=season_year, team__cfbd_id__in=sides
        ).values_list("team__cfbd_id", "pk")
    )
    missing = [side for team_id, side in sides.items() if team_id not in stored]
    if missing:
        conferences = {
            name.lower(): pk
            for name, pk in Conference.objects.values_list("name", "pk")
        }
        missing_ids = [side.team_id for side in missing]
        # ignore_conflicts leaves a row that already exists as it is; the ids
        # are read back because it returns none.
        Team.objects.bulk_create(
            [Team(cfbd_id=side.team_id, school=side.school) for side in missing],
            ignore_conflicts=True,
        )
        teams = dict(
            Team.objects.filter(cfbd_id__in=missing_ids).values_list("cfbd_id", "pk")
        )
        TeamSeason.objects.bulk_create(
            [
                TeamSeason(
                    team_id=teams[side.team_id],
                    season_id=season_year,
                    classification=side.classification,
                    conference_id=conferences.get(side.conference.lower()),
                )
                for side in missing
            ],
            ignore_conflicts=True,
        )
        stored.update(
            TeamSeason.objects.filter(
                season_id=season_year, team__cfbd_id__in=missing_ids
            ).values_list("team__cfbd_id", "pk")
        )
        for side in missing:
            logger.info(
                "Created %s team season for %s from /games",
                side.classification,
                side.school,
            )
    return stored


_DIVISION_ONE = frozenset({Classification.FBS, Classification.FCS})


def involves_division_one(record: GameRecord) -> bool:
    """Return whether FBS or FCS plays in ``record`` (a Division I game)."""
    return (
        record.home.classification in _DIVISION_ONE
        or record.away.classification in _DIVISION_ONE
    )


def _store(
    context: SyncContext, season_type: SeasonType, records: list[GameRecord]
) -> SyncResult:
    """Store one feed's games, kickoff changes and flags; return what changed.

    Games with no FBS or FCS side (Division II against Division II and so on)
    are not stored. They still count as in the feed, so a stored game is never
    flagged ``missing_from_feed`` just because it is not Division I.
    """
    year = context.season
    seen = {r.cfbd_id for r in records}
    kept = [r for r in records if involves_division_one(r)]
    if len(kept) < len(records):
        logger.info(
            "CFBD /games %s %d: skipped %d games with no FBS or FCS team",
            season_type,
            year,
            len(records) - len(kept),
        )
    records = kept
    changes: list[KickoffChange] = []
    weeks: set[int] = set()
    written = 0
    with transaction.atomic():
        Season.objects.get_or_create(year=year)
        team_seasons = _resolve_team_seasons(year, records)
        existing = {g.cfbd_id: g for g in Game.objects.filter(cfbd_id__in=seen)}
        now = timezone.now()
        incoming: list[Game] = []
        for r in records:
            incoming.append(
                Game(
                    cfbd_id=r.cfbd_id,
                    season_id=year,
                    week=r.week,
                    season_type=r.season_type,
                    start_date=r.start_date,
                    start_time_tbd=r.start_time_tbd,
                    neutral_site=r.neutral_site,
                    conference_game=r.conference_game,
                    home_team_season_id=team_seasons[r.home.team_id],
                    away_team_season_id=team_seasons[r.away.team_id],
                    home_points=r.home.points,
                    away_points=r.away.points,
                    completed=r.completed,
                    cancelled=r.cancelled,
                    missing_from_feed=False,
                )
            )

        pending: list[tuple[int, KickoffChange]] = []
        for game in incoming:
            before = existing.get(game.cfbd_id)
            if before is not None and (
                before.start_date != game.start_date
                or before.start_time_tbd != game.start_time_tbd
            ):
                pending.append(
                    (
                        game.cfbd_id,
                        KickoffChange(
                            game=before,
                            changed_at=now,
                            previous_start_date=before.start_date,
                            new_start_date=game.start_date,
                            previous_start_time_tbd=before.start_time_tbd,
                            new_start_time_tbd=game.start_time_tbd,
                            sync_run=context.run,
                        ),
                    )
                )

        # One diff per week so the result can say which weeks changed.
        by_week: dict[int, list[Game]] = {}
        for game in incoming:
            by_week.setdefault(game.week, []).append(game)
        for week, group in by_week.items():
            counts = diff_upsert(
                Game.objects.filter(cfbd_id__in=[g.cfbd_id for g in group]),
                group,
                key_fields=["cfbd_id"],
                update_fields=_UPDATE_FIELDS,
            )
            written += counts.written
            if counts.written:
                weeks.add(week)

        changes = [change for _, change in pending]
        if changes:
            KickoffChange.objects.bulk_create(changes)
            weeks.update(
                game.week
                for game in incoming
                if game.cfbd_id in {c for c, _ in pending}
            )

        # An empty feed is more likely a CFBD hiccup than a wiped schedule.
        if seen:
            scope = Game.objects.filter(
                season_id=year,
                season_type=season_type,
                completed=False,
                missing_from_feed=False,
            ).exclude(cfbd_id__in=seen)
            if context.week is not None:
                scope = scope.filter(week=context.week)
            gone = list(scope.values_list("pk", "week", "cfbd_id"))
            if gone:
                Game.objects.filter(pk__in=[pk for pk, _, _ in gone]).update(
                    missing_from_feed=True
                )
                weeks.update(week for _, week, _ in gone)
                written += len(gone)
                logger.warning(
                    "%d unfinished %d %s games missing from CFBD: %s",
                    len(gone),
                    year,
                    season_type,
                    [cfbd_id for _, _, cfbd_id in gone],
                )
        else:
            logger.warning("CFBD /games returned no %s games for %d", season_type, year)

        if changes:
            for change in changes:
                # Receivers run only if the data is really stored.
                transaction.on_commit(
                    lambda change=change: kickoff_changed.send(
                        sender=Game, game=change.game, change=change
                    )
                )
    return SyncResult(rows_upserted=written + len(changes), weeks=frozenset(weeks))


def sync_games(context: SyncContext) -> SyncResult:
    """Sync games for ``context.season`` (and week, if narrowed).

    Costs 2 CFBD calls for a whole season (regular season and postseason) and
    1 for a single week of the regular season.
    """
    if context.week is None:
        feeds = [(SeasonType.REGULAR, {}), (SeasonType.POSTSEASON, {})]
    else:
        feeds = [(SeasonType.REGULAR, {"week": context.week})]

    rows = 0
    weeks: set[int] = set()
    for season_type, extra in feeds:
        payload = context.client.get(
            GAMES_ENDPOINT,
            {"year": context.season, "seasonType": season_type.value, **extra},
        )
        result = _store(context, season_type, parse_games(payload, season_type))
        rows += result.rows_upserted
        weeks |= result.weeks
    return SyncResult(rows_upserted=rows, weeks=frozenset(weeks))


# Essential: kickoff and cancellation changes must keep syncing even when the
# quota guard has paused the other resources.
registry.register(GAMES, sync_games, depends_on=[TEAMS], essential=True, season_calls=2)
