"""What was known about each opponent when a game kicked off.

Everything here is read "strictly before this kickoff": the opponent's record
and its conference's strength count only earlier games, and a poll counts only
if it was stored by then (``predictions.services.poll_lookup``). Conference and
division are the opponent's ``TeamSeason`` for that season. A game with no
kickoff time cannot be placed, so it has no time-based facts.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime

from predictions.services.poll_lookup import newest_known
from rankings.services.rule_conditions import Opponent, RuleConditions
from stats.models import Classification, Game, Poll, TeamSeason
from stats.services.conference_strength import (
    is_independent,
    team_conference_strength_before,
)
from stats.services.opponent_filter import is_power_4


def _results(season: int) -> dict[int, list[tuple[datetime, int]]]:
    """Return ``{team season id: [(kickoff, margin)]}`` for every finished game."""
    rows = Game.objects.filter(
        season_id=season,
        completed=True,
        cancelled=False,
        start_date__isnull=False,
        home_points__isnull=False,
        away_points__isnull=False,
    ).values_list(
        "start_date",
        "home_team_season_id",
        "away_team_season_id",
        "home_points",
        "away_points",
    )
    found: defaultdict[int, list[tuple[datetime, int]]] = defaultdict(list)
    for kickoff, home, away, home_points, away_points in rows:
        if kickoff is None or home_points is None or away_points is None:
            continue  # excluded by the filter; narrows the types
        found[home].append((kickoff, home_points - away_points))
        found[away].append((kickoff, away_points - home_points))
    return found


def _polls(
    season: int, poll_types: set[str]
) -> dict[str, list[tuple[Poll, dict[int, int]]]]:
    """Return each wanted poll type's polls with ``{team season id: rank}``."""
    found: defaultdict[str, list[tuple[Poll, dict[int, int]]]] = defaultdict(list)
    polls = Poll.objects.filter(season_id=season, poll_type__in=poll_types)
    for poll in polls.prefetch_related("entries"):
        ranks = {
            entry.team_season_id: entry.rank
            for entry in poll.entries.all()  # ty: ignore[missing-attribute]  # reverse accessor is untyped
        }
        found[poll.poll_type].append((poll, ranks))
    return found


class OpponentFacts:
    """Look up the opponent facts the conditions of a scheme need, in bulk."""

    def __init__(
        self,
        season: int,
        conditions: Sequence[RuleConditions],
        kickoffs: Iterable[datetime],
    ) -> None:
        """Read what ``conditions`` ask about, for games at ``kickoffs``."""
        self.season = season
        rows = TeamSeason.objects.filter(season_id=season).values_list(
            "pk",
            "team__cfbd_id",
            "classification",
            "conference_id",
            "conference__cfbd_id",
            "conference__name",
        )
        self.teams = {row[0]: row[1:] for row in rows}
        self.results = (
            _results(season) if any(c.winning_record for c in conditions) else {}
        )
        self.polls = _polls(season, {c.poll for c in conditions if c.poll})
        self.strengths = (
            team_conference_strength_before(season, kickoffs)
            if any(c.strength for c in conditions)
            else {}
        )
        self._ranks: dict[tuple[str, datetime], dict[int, int]] = {}

    def _ranks_at(self, poll_type: str, kickoff: datetime) -> dict[int, int]:
        """Return the ranks of the ``poll_type`` poll in force at ``kickoff``."""
        key = (poll_type, kickoff)
        if key not in self._ranks:
            ranks = {poll.pk: table for poll, table in self.polls[poll_type]}
            poll = newest_known((poll for poll, _ in self.polls[poll_type]), kickoff)
            self._ranks[key] = ranks[poll.pk] if poll else {}
        return self._ranks[key]

    def at(self, team_season_id: int, kickoff: datetime | None) -> Opponent:
        """Return what was known about a team at ``kickoff``."""
        cfbd_id, level, conference_id, conference_cfbd_id, name = self.teams[
            team_season_id
        ]
        power_4 = is_power_4(conference_cfbd_id, cfbd_id, self.season)
        group_of_5 = (
            not power_4
            and level == Classification.FBS
            and name is not None
            and not is_independent(name)
        )
        winning = False
        ranks: dict[str, int] = {}
        strength = None
        if kickoff is not None:
            earlier = [
                margin
                for when, margin in self.results.get(team_season_id, ())
                if when < kickoff
            ]
            winning = sum(m > 0 for m in earlier) > sum(m < 0 for m in earlier)
            for poll_type in self.polls:
                rank = self._ranks_at(poll_type, kickoff).get(team_season_id)
                if rank is not None:
                    ranks[poll_type] = rank
            strength = self.strengths.get(kickoff, {}).get(team_season_id)
        return Opponent(
            winning_record=winning,
            power_4=power_4,
            group_of_5=group_of_5,
            conference_id=conference_id,
            level=level,
            ranks=ranks,
            conference_strength=strength,
        )
