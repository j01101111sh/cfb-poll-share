"""Compute a ranking's results and compare them with the polls.

The ranking uses season-to-date stats: every team's stored season totals.
As-of-week rankings need game-level data (E5-08) and are not built here, so the
week selector only chooses which poll release the ranking is compared with.

A delta is the poll's rank minus the ranking's rank, so a positive number means
the ranking likes the team more than the poll does (``▲3``). A team the poll did
not rank is ``NR``. A poll with no release in the chosen week gives no deltas.

Page requests never call CFBD: everything here reads the local warehouse.
"""

import logging
from dataclasses import dataclass
from typing import Literal

from rankings.models import RankingConfig
from rankings.services.compute import compute_ranking, resolve_season
from rankings.services.scoring import TeamScore
from stats.models import Poll, PollEntry, PollType, SeasonType, TeamSeason

logger = logging.getLogger(__name__)

# Shown in the table in this order.
POLL_ORDER: tuple[str, ...] = (PollType.AP, PollType.COACHES, PollType.CFP)

DeltaKind = Literal["up", "down", "same", "not_ranked", "no_poll"]


@dataclass(frozen=True, slots=True)
class PollWeek:
    """A release week that has at least one stored poll.

    ``key`` is what the week selector sends, such as ``regular-5``.
    """

    key: str
    season_type: str
    week: int
    label: str
    poll_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PollDelta:
    """How a team's ranking compares with one poll.

    ``poll_rank`` is the team's place in the poll (None when not ranked or when
    the poll was not released that week). ``amount`` is how many places the
    ranking rates the team above (positive) or below (negative) the poll.
    """

    kind: DeltaKind
    poll_rank: int | None = None
    amount: int = 0

    @property
    def text(self) -> str:
        """Return the short text shown in the table."""
        match self.kind:
            case "up":
                return f"▲{self.amount}"
            case "down":
                return f"▼{-self.amount}"
            case "same":
                return "="
            case "not_ranked":
                return "NR"
            case _:
                return "—"

    @property
    def description(self) -> str:
        """Return the delta in words, for screen readers."""
        match self.kind:
            case "up":
                return f"{self.amount} places above the poll's #{self.poll_rank}"
            case "down":
                return f"{-self.amount} places below the poll's #{self.poll_rank}"
            case "same":
                return f"same place as the poll's #{self.poll_rank}"
            case "not_ranked":
                return "not ranked in the poll"
            case _:
                return "no poll released this week"


@dataclass(frozen=True, slots=True)
class ComponentInfo:
    """One ranking component as the results page labels it."""

    key: str
    label: str
    short_label: str
    weight_share: float


@dataclass(frozen=True, slots=True)
class ResultRow:
    """One ranked team, its score, and how it compares with each poll."""

    rank: int
    team_season_id: int
    team: str
    conference: str
    composite: float
    contributions: dict[str, float]
    imputed: tuple[str, ...]
    deltas: dict[str, PollDelta]


@dataclass(frozen=True, slots=True)
class PollColumn:
    """A poll the table compares against, and whether the chosen week has it."""

    poll_type: str
    name: str
    released: bool


@dataclass(frozen=True, slots=True)
class RankingResults:
    """Everything the results page shows."""

    season: int
    components: tuple[ComponentInfo, ...]
    rows: tuple[ResultRow, ...]
    excluded_count: int
    warnings: tuple[str, ...]
    weeks: tuple[PollWeek, ...]
    selected_week: PollWeek | None
    poll_columns: tuple[PollColumn, ...]
    max_contribution: float


def poll_weeks(season: int) -> tuple[PollWeek, ...]:
    """Return the season's poll release weeks, earliest first."""
    grouped: dict[tuple[str, int], list[str]] = {}
    for poll in Poll.objects.filter(season_id=season):
        grouped.setdefault((poll.season_type, poll.week), []).append(poll.poll_type)
    order = {SeasonType.REGULAR: 0, SeasonType.POSTSEASON: 1}
    weeks: list[PollWeek] = []
    for (season_type, week), types in sorted(
        grouped.items(), key=lambda item: (order.get(item[0][0], 2), item[0][1])
    ):
        names = tuple(
            str(PollType(poll_type).label)
            for poll_type in POLL_ORDER
            if poll_type in types
        )
        prefix = "Postseason" if season_type == SeasonType.POSTSEASON else "Week"
        weeks.append(
            PollWeek(
                key=f"{season_type}-{week}",
                season_type=season_type,
                week=week,
                label=f"{prefix} {week}",
                poll_names=names,
            )
        )
    return tuple(weeks)


def choose_week(weeks: tuple[PollWeek, ...], requested: str) -> PollWeek | None:
    """Return the requested week, or the latest one when it is unknown."""
    for week in weeks:
        if week.key == requested:
            return week
    return weeks[-1] if weeks else None


def _poll_ranks(season: int, week: PollWeek | None) -> dict[str, dict[int, int]]:
    """Return ``{poll type: {team season id: rank}}`` for the chosen week.

    A poll with no release that week is absent from the result.
    """
    if week is None:
        return {}
    polls = Poll.objects.filter(
        season_id=season, season_type=week.season_type, week=week.week
    )
    ranks: dict[str, dict[int, int]] = {p.poll_type: {} for p in polls}
    entries = PollEntry.objects.filter(poll__in=polls).values_list(
        "poll__poll_type", "team_season_id", "rank"
    )
    for poll_type, team_season_id, rank in entries:
        ranks[poll_type][team_season_id] = rank
    return ranks


def _delta(
    own_rank: int, poll: dict[int, int] | None, team_season_id: int
) -> PollDelta:
    """Compare one team's rank with one poll (None when it was not released)."""
    if poll is None:
        return PollDelta(kind="no_poll")
    poll_rank = poll.get(team_season_id)
    if poll_rank is None:
        return PollDelta(kind="not_ranked")
    amount = poll_rank - own_rank
    kind: DeltaKind = "up" if amount > 0 else "down" if amount < 0 else "same"
    return PollDelta(kind=kind, poll_rank=poll_rank, amount=amount)


def build_results(config: RankingConfig, requested_week: str = "") -> RankingResults:
    """Score ``config`` on season-to-date stats and compare it with the polls.

    Scoring goes through ``compute_ranking``, so it is cached until the config
    or the season's data changes.
    """
    season = resolve_season(config)
    stored_components = list(config.components.select_related("stat"))
    weeks = poll_weeks(season)
    week = choose_week(weeks, requested_week)
    ranks = _poll_ranks(season, week)
    columns = tuple(
        PollColumn(
            poll_type=poll_type,
            name=str(PollType(poll_type).label),
            released=poll_type in ranks,
        )
        for poll_type in POLL_ORDER
    )
    if not stored_components:
        return RankingResults(
            season=season,
            components=(),
            rows=(),
            excluded_count=0,
            warnings=(),
            weeks=weeks,
            selected_week=week,
            poll_columns=columns,
            max_contribution=0.0,
        )

    result = compute_ranking(config).result
    # Scores are keyed by team id; polls are keyed by that team's season row.
    team_seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(
            season_id=season, team_id__in=[score.team_id for score in result.scores]
        ).select_related("team", "conference")
    }
    rows = tuple(_row(score, team_seasons, ranks) for score in result.scores)
    infos = tuple(
        ComponentInfo(
            key=c.stat.key,
            label=c.stat.label,
            short_label=c.stat.short_label,
            weight_share=result.weights[c.stat.key],
        )
        for c in stored_components
    )
    max_contribution = max(
        (abs(v) for row in rows for v in row.contributions.values()), default=0.0
    )
    logger.debug(
        "Ranking %s: %d teams ranked, %d excluded",
        config.pk,
        len(rows),
        len(result.excluded),
    )
    return RankingResults(
        season=season,
        components=infos,
        rows=rows,
        excluded_count=len(result.excluded),
        warnings=result.warnings,
        weeks=weeks,
        selected_week=week,
        poll_columns=columns,
        max_contribution=max_contribution,
    )


def _row(
    score: TeamScore,
    team_seasons: dict[int, TeamSeason],
    ranks: dict[str, dict[int, int]],
) -> ResultRow:
    """Build one result row from a team's score."""
    team_season = team_seasons[score.team_id]
    return ResultRow(
        rank=score.rank,
        team_season_id=team_season.pk,
        team=team_season.team.school,
        conference=team_season.conference.name if team_season.conference else "",
        composite=score.composite,
        contributions=dict(score.contributions),
        imputed=score.imputed,
        deltas={
            poll_type: _delta(score.rank, ranks.get(poll_type), team_season.pk)
            for poll_type in POLL_ORDER
        },
    )
