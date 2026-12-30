"""Hand-ordered rankings: parse a posted order, check it, move teams, save it.

The manual page posts parallel lists ``team`` (team ids) and ``note``, in the
order the owner arranged them. The order of the posted lists *is* the ranking.
Moving, adding and removing teams without JavaScript are buttons that post the
same lists and draw the page again, mirroring the formula builder.

Nothing here calls CFBD: the picker reads the teams already stored for the
season.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from django.db import transaction

from rankings.models import ManualRankingEntry, Mode, RankingConfig
from rankings.models.manual_ranking_entry import MAX_NOTE_LENGTH
from rankings.services.compute import cohort_filter, resolve_season
from rankings.services.config_hash import replacing_rows
from stats.models import Team, TeamSeason

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

# A hand-made list is a top 25, the size the polls compare against.
MAX_TEAMS = 25

Direction = Literal["up", "down"]


@dataclass(slots=True)
class ManualRow:
    """One team in the order being edited, with its note and any problem."""

    team: Team
    note: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class TeamChoice:
    """A team the owner may add, as the picker lists it."""

    team_id: int
    school: str
    conference: str


def parse_manual_rows(team_ids: Sequence[str], notes: Sequence[str]) -> list[ManualRow]:
    """Return the posted order as rows.

    ``notes`` pairs with ``team_ids`` by position. Ids that are not numbers or
    name no team are dropped, and a team listed twice keeps its first place.
    """
    wanted: list[tuple[int, str]] = []
    seen: set[int] = set()
    for index, raw in enumerate(team_ids):
        try:
            team_id = int(raw)
        except ValueError:
            continue
        if team_id in seen:
            continue
        seen.add(team_id)
        note = notes[index] if index < len(notes) else ""
        wanted.append((team_id, note.strip()))
    teams = Team.objects.in_bulk([team_id for team_id, _ in wanted])
    return [
        ManualRow(team=teams[team_id], note=note)
        for team_id, note in wanted
        if team_id in teams
    ]


def eligible_choices(config: RankingConfig) -> list[TeamChoice]:
    """Return the teams the config's season and cohort allow, by school name."""
    season = resolve_season(config)
    rows = (
        TeamSeason.objects.filter(cohort_filter(config, ""), season_id=season)
        .select_related("team", "conference")
        .order_by("team__school")
    )
    return [
        TeamChoice(
            team_id=row.team_id,
            school=row.team.school,
            conference=row.conference.name if row.conference else "",
        )
        for row in rows
    ]


def row_errors(config: RankingConfig, rows: Sequence[ManualRow]) -> list[str]:
    """Check ``rows`` and return the problems, also setting each row's ``error``.

    The order needs 1 to 25 teams, every team must play in the ranking's season
    and cohort, and a note can be at most 280 characters. These checks run on
    the server whatever the browser did.
    """
    problems: list[str] = []
    if not rows:
        problems.append("Add at least one team.")
    if len(rows) > MAX_TEAMS:
        problems.append(f"A hand-ordered ranking has at most {MAX_TEAMS} teams.")
    allowed = {choice.team_id for choice in eligible_choices(config)}
    for row in rows:
        if row.team.pk not in allowed:
            row.error = "Not in this ranking's season and cohort."
        elif len(row.note) > MAX_NOTE_LENGTH:
            row.error = f"Notes can be at most {MAX_NOTE_LENGTH} characters."
        if row.error:
            problems.append(f"{row.team.school}: {row.error}")
    return problems


def add_team(rows: list[ManualRow], team_id: str) -> list[ManualRow]:
    """Return ``rows`` with ``team_id`` added at the bottom (if valid and new)."""
    if len(rows) >= MAX_TEAMS:
        return rows
    present = {row.team.pk for row in rows}
    return rows + [
        r for r in parse_manual_rows([team_id], []) if r.team.pk not in present
    ]


def remove_team(rows: list[ManualRow], team_id: str) -> list[ManualRow]:
    """Return ``rows`` without the team ``team_id``."""
    return [row for row in rows if str(row.team.pk) != team_id]


def move_team(
    rows: list[ManualRow], team_id: str, direction: Direction
) -> list[ManualRow]:
    """Return ``rows`` with the team moved one place up or down.

    Moving the first team up or the last team down changes nothing.
    """
    ids = [str(row.team.pk) for row in rows]
    if team_id not in ids:
        return rows
    index = ids.index(team_id)
    target = index - 1 if direction == "up" else index + 1
    if not 0 <= target < len(rows):
        return rows
    moved = list(rows)
    moved[index], moved[target] = moved[target], moved[index]
    return moved


def save_manual_ranking(
    config: RankingConfig, owner: User, rows: Sequence[ManualRow]
) -> RankingConfig:
    """Save ``config`` as a hand-ordered ranking with ``rows`` as its order.

    A new ranking is owned by ``owner``; an existing one keeps its owner and
    its mode. Every entry is rewritten with positions 1, 2, 3 ..., and the
    config is saved again afterwards so ``config_hash`` covers the new order.
    """
    with transaction.atomic():
        if config._state.adding:
            config.owner = owner
            config.mode = Mode.MANUAL
        config.save()
        with replacing_rows():
            config.manual_entries.all().delete()
        ManualRankingEntry.objects.bulk_create(
            ManualRankingEntry(
                config=config, team=row.team, position=position, note=row.note
            )
            for position, row in enumerate(rows, start=1)
        )
        config.save()
    logger.info("Saved hand-ordered ranking %s with %d teams", config.pk, len(rows))
    return config
