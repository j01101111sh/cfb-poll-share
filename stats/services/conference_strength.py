"""Conference strength, from how a conference's teams do outside it.

A conference's league record says little about its strength, because its
teams mostly beat each other. The honest evidence is non-conference play, so
the measure is built from those games only (no new data, no CFBD calls).

The measure
-----------
**Conference strength** is the conference's win percentage in non-conference
games **against FBS opponents** (a tie counts half). It is a fraction from 0
to 1 and is None when the conference has played no such game yet.

- A game is non-conference when its two teams are not in the same conference
  that season. Membership is the game's own ``TeamSeason`` rows, so
  realignment never rewrites an earlier season. Teams with no conference, and
  the FBS Independents (who are not a league), never play a conference game.
- Games against FCS or lower-division opponents are not in the strength. They
  are shown on their own (``lower_record``) so a conference that scheduled
  many cupcakes is visible, not rewarded.
- Both teams of a game count for their own conference, so a game between two
  conferences counts for both.

``margin`` is the average points margin in those same games. The top and
bottom team are by overall win percentage (ties broken by margin).

Games count as in ``game_totals.counted_games``: completed, not cancelled,
scored and already kicked off. ``before`` narrows that to games that kicked
off strictly before a moment, and drops games with no kickoff time, so an
as-of-week read can never see a game on or after its cutoff.

The team stat ``team.conference_strength`` is the value of the team's own
conference. It is worked out per season in Python and handed to the database
as constants (as strength of record is), so it can be sorted and ranked
without being stored.
"""

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db.models import QuerySet

from stats.models import Classification, Game, TeamSeason
from stats.services.game_totals import counted_games

logger = logging.getLogger(__name__)

CONFERENCE_STRENGTH_KEY = "team.conference_strength"


@dataclass(slots=True)
class Record:
    """Wins, losses and ties, with the points margin summed over the games."""

    wins: int = 0
    losses: int = 0
    ties: int = 0
    margin: int = 0

    @property
    def games(self) -> int:
        """Return the number of games."""
        return self.wins + self.losses + self.ties

    @property
    def win_pct(self) -> float | None:
        """Return win percentage (a tie is half a win), None with no games."""
        return (self.wins + 0.5 * self.ties) / self.games if self.games else None

    @property
    def average_margin(self) -> float | None:
        """Return the mean points margin, None with no games."""
        return self.margin / self.games if self.games else None

    def add(self, scored: int, allowed: int) -> None:
        """Count one game."""
        self.margin += scored - allowed
        if scored > allowed:
            self.wins += 1
        elif scored < allowed:
            self.losses += 1
        else:
            self.ties += 1


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamStanding:
    """A team's overall record, for naming a conference's top and bottom team."""

    team_season_id: int
    team_id: int
    school: str
    record: Record


@dataclass(frozen=True, slots=True, kw_only=True)
class ConferenceStrength:
    """One conference's strength and the results behind it."""

    conference_id: int
    name: str
    teams: int
    strength: float | None
    vs_fbs: Record
    vs_lower: Record
    top: TeamStanding | None
    bottom: TeamStanding | None
    team_season_ids: tuple[int, ...] = field(default=())
    # Every member with its overall record, unordered.
    members: tuple[TeamStanding, ...] = field(default=())

    @property
    def margin(self) -> float | None:
        """Return the average margin against FBS non-conference opponents."""
        return self.vs_fbs.average_margin


@dataclass(frozen=True, slots=True)
class _Side:
    """One team's view of a game."""

    team_season_id: int
    conference_id: int | None
    classification: str
    scored: int
    allowed: int


def is_independent(name: str) -> bool:
    """Return whether a conference name is CFBD's grouping of independents."""
    return "independent" in name.lower()


def _games(season_id: int, before: datetime | None) -> list[tuple[_Side, _Side]]:
    """Return ``(home, away)`` views of each counted game in the season."""
    games = counted_games().filter(season_id=season_id)
    if before is not None:
        # ``lt`` also drops games with no kickoff time, which cannot be placed.
        games = games.filter(start_date__lt=before)
    return [sides for _, sides in _game_rows(games, "pk")]


def _game_rows(
    games: QuerySet[Game], first: str
) -> list[tuple[Any, tuple[_Side, _Side]]]:
    """Return ``(first field, (home, away))`` for each of ``games``."""
    rows = games.values_list(
        first,
        "home_team_season_id",
        "home_team_season__conference_id",
        "home_team_season__classification",
        "home_points",
        "away_team_season_id",
        "away_team_season__conference_id",
        "away_team_season__classification",
        "away_points",
    )
    return [
        (
            key,
            (
                _Side(h_ts, h_conf, h_class, h_pts or 0, a_pts or 0),
                _Side(a_ts, a_conf, a_class, a_pts or 0, h_pts or 0),
            ),
        )
        for key, h_ts, h_conf, h_class, h_pts, a_ts, a_conf, a_class, a_pts in rows
    ]


def conference_strengths(
    season_id: int, *, before: datetime | None = None
) -> list[ConferenceStrength]:
    """Return every FBS conference of the season with its strength, by name.

    ``before`` counts only games that kicked off strictly before it.
    """
    members = list(
        TeamSeason.objects.filter(
            season_id=season_id,
            classification=Classification.FBS,
            conference__isnull=False,
        ).values_list(
            "pk", "team_id", "team__school", "conference_id", "conference__name"
        )
    )
    names = {conf: name for _, _, _, conf, name in members}
    independent = {conf for conf, name in names.items() if is_independent(name)}
    vs_fbs: defaultdict[int, Record] = defaultdict(Record)
    vs_lower: defaultdict[int, Record] = defaultdict(Record)
    overall: defaultdict[int, Record] = defaultdict(Record)
    for home, away in _games(season_id, before):
        for side in (home, away):
            overall[side.team_season_id].add(side.scored, side.allowed)
        _count_non_conference(home, away, independent, vs_fbs, vs_lower)
    by_conf: defaultdict[int, list[TeamStanding]] = defaultdict(list)
    for ts_id, team_id, school, conf, _ in members:
        by_conf[conf].append(
            TeamStanding(
                team_season_id=ts_id,
                team_id=team_id,
                school=school,
                record=overall.get(ts_id, Record()),
            )
        )
    result = []
    for conf, standings in by_conf.items():
        played = [s for s in standings if s.record.games]
        ranked = sorted(
            played,
            key=lambda s: (-(s.record.win_pct or 0), -(s.record.margin), s.school),
        )
        fbs = vs_fbs.get(conf, Record())
        result.append(
            ConferenceStrength(
                conference_id=conf,
                name=names[conf],
                teams=len(standings),
                strength=fbs.win_pct,
                vs_fbs=fbs,
                vs_lower=vs_lower.get(conf, Record()),
                top=ranked[0] if ranked else None,
                bottom=ranked[-1] if len(ranked) > 1 else None,
                team_season_ids=tuple(s.team_season_id for s in standings),
                members=tuple(standings),
            )
        )
    return sorted(result, key=lambda c: c.name)


def team_conference_strength_before(
    season_id: int, moments: Iterable[datetime]
) -> dict[datetime, dict[int, float]]:
    """Return ``team_conference_strength`` as of each of ``moments``, in one pass.

    Each moment counts only games that kicked off strictly before it, exactly as
    ``before`` does, but the games are read once however many moments there are.
    """
    members = list(
        TeamSeason.objects.filter(
            season_id=season_id,
            classification=Classification.FBS,
            conference__isnull=False,
        ).values_list("pk", "conference_id", "conference__name")
    )
    independent = {conf for _, conf, name in members if is_independent(name)}
    games = (
        counted_games()
        .filter(season_id=season_id, start_date__isnull=False)
        .order_by("start_date", "pk")
    )
    rows = _game_rows(games, "start_date")
    vs_fbs: defaultdict[int, Record] = defaultdict(Record)
    out: dict[datetime, dict[int, float]] = {}
    index = 0
    for moment in sorted(set(moments)):
        while index < len(rows) and rows[index][0] < moment:
            home, away = rows[index][1]
            _count_non_conference(home, away, independent, vs_fbs)
            index += 1
        strengths: dict[int, float] = {}
        for team_season_id, conf, _ in members:
            share = vs_fbs[conf].win_pct if conf in vs_fbs else None
            if share is not None:
                strengths[team_season_id] = share
        out[moment] = strengths
    return out


def _count_non_conference(
    home: _Side,
    away: _Side,
    independent: set[int],
    vs_fbs: defaultdict[int, Record],
    vs_lower: defaultdict[int, Record] | None = None,
) -> None:
    """Add one game to each side's conference record, if it was non-conference.

    FBS opponents go to ``vs_fbs``; others to ``vs_lower`` when it is given.
    """
    for side, other in ((home, away), (away, home)):
        conf = side.conference_id
        if conf is None or side.classification != Classification.FBS:
            continue
        if conf == other.conference_id and conf not in independent:
            continue
        if other.classification == Classification.FBS:
            vs_fbs[conf].add(side.scored, side.allowed)
        elif vs_lower is not None:
            vs_lower[conf].add(side.scored, side.allowed)


def team_conference_strength(
    season_id: int, *, before: datetime | None = None
) -> dict[int, float]:
    """Return ``{team season id: its conference's strength}`` for the season.

    FBS teams in a conference with no non-conference FBS game yet are absent.
    """
    return {
        team_season_id: row.strength
        for row in conference_strengths(season_id, before=before)
        if row.strength is not None
        for team_season_id in row.team_season_ids
    }
