"""Sync conferences, teams and season memberships from CFBD.

Two requests per run: ``/conferences`` and ``/teams?year=``. Each team gets one
``TeamSeason`` for the season synced, holding its conference and division, so
realignment never rewrites an earlier season. ``Team`` keeps only identity
(name, colours, logo) and is refreshed only by the team's latest season.

Logos are downloaded once, after the database work, and are not CFBD calls.
"""

import logging
from dataclasses import dataclass

from django.db import transaction

from stats.models import Classification, Conference, Season, Team, TeamSeason
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert, unique_by_key
from stats.services.sync_registry import TEAMS, SyncContext, SyncResult, registry
from stats.services.team_logos import defer_logo_downloads, download_logo

logger = logging.getLogger(__name__)

CONFERENCES_ENDPOINT = "/conferences"
TEAMS_ENDPOINT = "/teams"

_DIVISIONS: dict[str, Classification] = {
    "fbs": Classification.FBS,
    "fcs": Classification.FCS,
}


@dataclass(frozen=True, slots=True)
class TeamRecord:
    """One team from ``/teams``, already validated."""

    cfbd_id: int
    school: str
    mascot: str
    abbreviation: str
    color: str
    alternate_color: str
    alternate_names: list[str]
    conference: str
    classification: Classification
    logo_url: str


def _text(record: dict[str, JSONValue], key: str) -> str:
    """Return ``record[key]`` if it is a string, else an empty string."""
    value = record.get(key)
    return value if isinstance(value, str) else ""


def _records(payload: JSONValue, endpoint: str) -> list[dict[str, JSONValue]]:
    """Return the objects in a list payload, logging anything else."""
    if not isinstance(payload, list):
        logger.error(
            "CFBD %s returned %s, not a list", endpoint, type(payload).__name__
        )
        return []
    objects = [item for item in payload if isinstance(item, dict)]
    if len(objects) != len(payload):
        logger.warning(
            "CFBD %s: ignored %d non-object rows", endpoint, len(payload) - len(objects)
        )
    return objects


def parse_conferences(payload: JSONValue) -> list[Conference]:
    """Build unsaved conferences from a ``/conferences`` body.

    Rows without an integer ``id`` or a ``name`` are skipped and logged.
    """
    conferences: list[Conference] = []
    for record in _records(payload, CONFERENCES_ENDPOINT):
        cfbd_id, name = record.get("id"), _text(record, "name")
        if not isinstance(cfbd_id, int) or isinstance(cfbd_id, bool) or not name:
            logger.warning("Skipping conference row without id or name")
            continue
        division = _text(record, "classification").lower()
        conferences.append(
            Conference(
                cfbd_id=cfbd_id,
                name=name,
                short_name=_text(record, "shortName"),
                abbreviation=_text(record, "abbreviation"),
                # fbs/fcs are kept; ii, iii and anything else are "other".
                classification=(
                    _DIVISIONS.get(division, Classification.OTHER) if division else ""
                ),
            )
        )
    return unique_by_key(conferences, ["cfbd_id"])


def parse_teams(payload: JSONValue) -> list[TeamRecord]:
    """Return the FBS and FCS teams in a ``/teams`` body.

    Teams in other divisions, and rows without an id or school, are skipped.
    """
    teams: dict[int, TeamRecord] = {}
    skipped = 0
    for record in _records(payload, TEAMS_ENDPOINT):
        cfbd_id, school = record.get("id"), _text(record, "school")
        division = _DIVISIONS.get(_text(record, "classification").lower())
        if (
            not isinstance(cfbd_id, int)
            or isinstance(cfbd_id, bool)
            or not school
            or division is None
        ):
            skipped += 1
            continue
        alternates = record.get("alternateNames")
        logos = record.get("logos")
        teams[cfbd_id] = TeamRecord(
            cfbd_id=cfbd_id,
            school=school,
            mascot=_text(record, "mascot"),
            abbreviation=_text(record, "abbreviation"),
            color=_text(record, "color"),
            alternate_color=_text(record, "alternateColor"),
            alternate_names=(
                [name for name in alternates if isinstance(name, str)]
                if isinstance(alternates, list)
                else []
            ),
            conference=_text(record, "conference"),
            classification=division,
            logo_url=(
                next((url for url in logos if isinstance(url, str)), "")
                if isinstance(logos, list)
                else ""
            ),
        )
    if skipped:
        logger.info("CFBD /teams: skipped %d rows that are not FBS or FCS", skipped)
    return list(teams.values())


def _store(
    season_year: int, conferences: list[Conference], records: list[TeamRecord]
) -> int:
    """Upsert conferences, teams and this season's memberships; return rows written."""
    with transaction.atomic():
        written = diff_upsert(
            Conference.objects.all(),
            conferences,
            key_fields=["cfbd_id"],
            update_fields=["name", "short_name", "abbreviation", "classification"],
        ).written
        Season.objects.get_or_create(year=season_year)

        # A later season already holds the team's current identity; an older
        # sync must not overwrite it with stale names or colours.
        later = set(
            TeamSeason.objects.filter(season_id__gt=season_year).values_list(
                "team__cfbd_id", flat=True
            )
        )
        teams = [
            Team(
                cfbd_id=r.cfbd_id,
                school=r.school,
                mascot=r.mascot,
                abbreviation=r.abbreviation,
                color=r.color,
                alternate_color=r.alternate_color,
                alternate_names=r.alternate_names,
            )
            for r in records
            if r.cfbd_id not in later
        ]
        written += diff_upsert(
            Team.objects.all(),
            teams,
            key_fields=["cfbd_id"],
            update_fields=[
                "school",
                "mascot",
                "abbreviation",
                "color",
                "alternate_color",
                "alternate_names",
            ],
        ).written

        team_ids = dict(
            Team.objects.filter(cfbd_id__in=[r.cfbd_id for r in records]).values_list(
                "cfbd_id", "pk"
            )
        )
        conference_ids = {
            name.lower(): pk
            for name, pk in Conference.objects.values_list("name", "pk")
        }
        memberships: list[TeamSeason] = []
        for record in records:
            conference_id = conference_ids.get(record.conference.lower())
            if record.conference != "" and conference_id is None:
                logger.warning(
                    "Team %s has unknown conference %r; leaving it unset",
                    record.school,
                    record.conference,
                )
            memberships.append(
                TeamSeason(
                    team_id=team_ids[record.cfbd_id],
                    season_id=season_year,
                    conference_id=conference_id,
                    classification=record.classification,
                )
            )
        written += diff_upsert(
            TeamSeason.objects.filter(season_id=season_year),
            memberships,
            key_fields=["team", "season"],
            update_fields=["conference", "classification"],
        ).written
    return written


def _download_missing_logos(records: list[TeamRecord]) -> None:
    """Download the logo of every team that has none yet; never raises."""
    pending = {r.cfbd_id: r.logo_url for r in records if r.logo_url}
    if defer_logo_downloads(pending):
        logger.info("Logo downloads deferred until the logos archive is restored")
        return
    for team in Team.objects.filter(cfbd_id__in=pending, logo_path=""):
        path = download_logo(team, pending[team.cfbd_id])
        if path is not None:
            Team.objects.filter(pk=team.pk).update(logo_path=path)


def sync_teams(context: SyncContext) -> SyncResult:
    """Sync conferences, teams and memberships for ``context.season``.

    Costs two CFBD calls. A run narrowed to one week skips the sync when the
    season's memberships are already stored, because rosters do not change
    week to week.
    """
    if (
        context.week is not None
        and TeamSeason.objects.filter(season_id=context.season).exists()
    ):
        logger.info("Teams for %d already synced; skipping", context.season)
        return SyncResult()

    conferences = parse_conferences(context.client.get(CONFERENCES_ENDPOINT))
    records = parse_teams(context.client.get(TEAMS_ENDPOINT, {"year": context.season}))
    if not records:
        logger.error("CFBD /teams returned no FBS or FCS teams for %d", context.season)
        return SyncResult()

    written = _store(context.season, conferences, records)
    # After the transaction: network downloads must not hold a database lock.
    _download_missing_logos(records)
    return SyncResult(rows_upserted=written)


registry.register(TEAMS, sync_teams, season_calls=2)
