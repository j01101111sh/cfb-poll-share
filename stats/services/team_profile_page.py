"""Everything the team profile page shows for one team and season (E11-02).

The page is built from the E11-01 query services (``profile_splits``,
``profile_trends``, ``profile_percentile``); nothing here calls CFBD or stores
a derived value. Games are counted as of now, so only results that have
happened appear (``game_totals.counted_games``).

Query cost: the team, its seasons and the page header are a handful of queries;
each percentile bar costs 4 plus 2 for its medians, and the splits, trend and game log cost 3 each.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from core.services import features
from core.services.tables import Column, Table, build_table
from stats.models import (
    PlayerSeason,
    PollEntry,
    PollType,
    StatDefinition,
    StatEntity,
    Team,
    TeamSeason,
)
from stats.services.game_links import game_link
from stats.services.opponent_filter import (
    OpponentFilter,
    OpponentScope,
    parse_scope,
)
from stats.services.profile_games import (
    GameLine,
    InvalidProfileQueryError,
    Result,
    Venue,
    load_team_log,
)
from stats.services.profile_links import matchup_url, player_url
from stats.services.profile_percentile import (
    Cohort,
    stat_percentile,
    team_cohort_median,
)
from stats.services.profile_splits import SplitGroup, team_splits
from stats.services.profile_trends import team_trends
from stats.services.stat_format import MISSING, format_stat_value
from stats.services.team_codes import team_path
from stats.services.team_logos import logo_file

logger = logging.getLogger(__name__)

# Stats with a percentile bar, in display order. A stat that is not defined yet
# (an empty warehouse, a retired stat) is left out rather than failing the page.
PERCENTILE_STAT_KEYS: tuple[str, ...] = (
    "team.points_per_game",
    "team.points_allowed_per_game",
    "team.scoring_margin",
    "team.total_yards_per_game",
    "team.total_yards_allowed_per_game",
    "team.yards_per_play",
    "team.yards_per_play_allowed",
    "team.turnover_margin_per_game",
    "team.off_ppa",
    "team.def_ppa",
    "team.off_success_rate",
    "team.def_success_rate",
)

# Stats the weekly trend chart can show. Season-only stats (PPA, success rate)
# have no per-game rows, so they are not offered here.
TREND_STAT_KEYS: tuple[str, ...] = (
    "team.points_per_game",
    "team.points_allowed_per_game",
    "team.scoring_margin",
    "team.total_yards_per_game",
    "team.total_yards_allowed_per_game",
    "team.yards_per_play",
    "team.yards_per_play_allowed",
    "team.turnover_margin_per_game",
)

# Stats shown in the home/away, conference and win/loss splits.
SPLIT_STAT_KEYS: tuple[str, ...] = (
    "team.points_per_game",
    "team.points_allowed_per_game",
    "team.total_yards_per_game",
    "team.total_yards_allowed_per_game",
)

# Players listed under the roster heading; a larger roster is cut off.
MAX_ROSTER = 150

POLL_ORDER: tuple[str, ...] = (PollType.AP, PollType.COACHES, PollType.CFP)


@dataclass(frozen=True, slots=True, kw_only=True)
class PollRank:
    """A team's rank in the latest poll of one kind this season."""

    label: str
    rank: int
    week: int


@dataclass(frozen=True, slots=True, kw_only=True)
class PercentileBar:
    """One stat's value and where it stands among FBS teams (best is 100)."""

    key: str
    label: str
    value: str
    percentile: float
    rank: int
    cohort_size: int
    # Formatted medians of the FBS and of the team's conference; MISSING when the
    # cohort does not apply (an independent has no conference median).
    fbs_median: str = MISSING
    conference_median: str = MISSING


@dataclass(frozen=True, slots=True, kw_only=True)
class SeasonLink:
    """A link to the same profile in another season."""

    year: int
    href: str
    current: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopeChoice:
    """One opponent filter choice, as a form option."""

    value: str
    label: str
    selected: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class TrendChoice:
    """One stat the trend chart can show, as a form option."""

    key: str
    label: str
    selected: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class TrendChart:
    """The weekly trend of the chosen stat, ready for the chart and its table."""

    stat_label: str
    chart: dict[str, object]
    table: Table


@dataclass(frozen=True, slots=True, kw_only=True)
class RosterEntry:
    """One player of the season; ``href`` is the player's profile."""

    name: str
    position: str
    jersey: int | None
    href: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SplitSection:
    """One split (venue, opponent or result) as a table."""

    label: str
    table: Table


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamProfile:
    """The page's content. ``season`` is None for a team with no stored season."""

    team: Team
    season: int | None
    logo_url: str | None
    conference: str
    conference_id: int | None
    classification: str
    record: str
    conference_record: str
    polls: tuple[PollRank, ...]
    seasons: tuple[SeasonLink, ...]
    bars: tuple[PercentileBar, ...]
    games: int
    game_log: Table | None
    splits: tuple[SplitSection, ...]
    trend_choices: tuple[TrendChoice, ...]
    trend: TrendChart | None
    roster: tuple[RosterEntry, ...]
    roster_total: int
    matchup_href: str | None
    # The opponent filter: the choices, the active one, and a sentence for it.
    scope: str = OpponentScope.ALL.value
    scope_choices: tuple[ScopeChoice, ...] = ()
    scope_summary: str = ""
    trend_key: str = ""


def _scope_choices(active: OpponentScope) -> tuple[ScopeChoice, ...]:
    """Return the opponent filter options, the active one selected."""
    labels = {
        OpponentScope.ALL: "All opponents",
        OpponentScope.POWER_4: "Power 4 opponents",
        OpponentScope.CONFERENCE: "Conference opponents",
    }
    return tuple(
        ScopeChoice(value=s.value, label=label, selected=s == active)
        for s, label in labels.items()
    )


def _scope_summary(scope: OpponentScope, games: int) -> str:
    """Return the sentence naming the active filter, or "" when none applies."""
    if scope == OpponentScope.ALL:
        return ""
    noun = "game" if games == 1 else "games"
    return f"Showing games against {scope.description}, {games} {noun}"


def _record(lines: Sequence[GameLine]) -> str:
    """Return ``W-L`` (or ``W-L-T`` when there is a tie) for ``lines``."""
    wins = sum(1 for line in lines if line.result == Result.WIN)
    losses = sum(1 for line in lines if line.result == Result.LOSS)
    ties = len(lines) - wins - losses
    return f"{wins}-{losses}" + (f"-{ties}" if ties else "")


def _logo_url(team: Team) -> str | None:
    """Return the locally served logo URL, or None when none was downloaded."""
    if logo_file(team) is None:
        return None
    return reverse("stats:team-logo", kwargs={"cfbd_id": team.cfbd_id})


def _poll_ranks(team_season: TeamSeason) -> tuple[PollRank, ...]:
    """Return the team's rank in the latest poll of each kind that ranks it."""
    entries = PollEntry.objects.filter(team_season=team_season).select_related("poll")
    latest: dict[str, PollEntry] = {}
    for entry in entries:
        poll = entry.poll
        current = latest.get(poll.poll_type)
        # Postseason polls follow every regular-season poll of the year.
        order = (poll.season_type == "postseason", poll.week)
        if current is None or order > (
            current.poll.season_type == "postseason",
            current.poll.week,
        ):
            latest[poll.poll_type] = entry
    return tuple(
        PollRank(
            label=str(PollType(kind).label),
            rank=latest[kind].rank,
            week=latest[kind].poll.week,
        )
        for kind in POLL_ORDER
        if kind in latest
    )


def venue_prefix(venue: Venue) -> str:
    """Return the word before the opponent: vs, at, or vs (neutral)."""
    return {Venue.HOME: "vs", Venue.AWAY: "at", Venue.NEUTRAL: "vs (N)"}[venue]


def _game_log(
    lines: Sequence[GameLine],
    chosen: StatDefinition | None,
    values: Mapping[int, float | None],
) -> Table:
    """Lay the season's games out as a table, with the chosen stat last."""
    columns = [
        Column(label="Wk", frozen=True),
        Column(label="Opponent", frozen=True),
        Column(label="Date"),
        Column(label="Result"),
    ]
    if chosen is not None:
        columns.append(Column(label=chosen.short_label or chosen.key, numeric=True))
    rows: list[list[object]] = []
    for line in lines:
        row: list[object] = [
            line.week,
            game_link(line.game_id, f"{venue_prefix(line.venue)} {line.opponent}"),
            timezone.localtime(line.start_date).strftime("%b %-d")
            if line.start_date
            else MISSING,
            f"{line.result.value[0].upper()} {line.points_for}-{line.points_against}",
        ]
        if chosen is not None:
            row.append(format_stat_value(chosen, values.get(line.game_id)))
        rows.append(row)
    return build_table(
        caption="Game log",
        columns=columns,
        rows=rows,
        empty_title="No games played yet",
        empty_message="Results appear after each game is final.",
        table_id="game-log",
    )


def split_table(group: SplitGroup, definitions: Sequence[StatDefinition]) -> Table:
    """Lay one split's parts out as a table, a column per stat."""
    columns = [
        Column(label=group.label, frozen=True),
        Column(label="Games", numeric=True),
        *(Column(label=d.short_label or d.key, numeric=True) for d in definitions),
    ]
    rows = [
        [
            row.label,
            row.games,
            *(
                format_stat_value(d, row.stats[d.key].value) if row.games else MISSING
                for d in definitions
            ),
        ]
        for row in group.rows
    ]
    return build_table(
        caption=f"{group.label} split",
        columns=columns,
        rows=rows,
        table_id=f"split-{group.kind.value}",
    )


def load_stat_definitions(keys: Sequence[str]) -> dict[str, StatDefinition]:
    """Return the defined stats among ``keys``, in the order of ``keys``."""
    found = {d.key: d for d in StatDefinition.objects.filter(key__in=list(keys))}
    return {key: found[key] for key in keys if key in found}


def _median_text(
    definition: StatDefinition, team_season: TeamSeason, cohort: Cohort
) -> str:
    """Return the formatted cohort median, or MISSING when there is none."""
    median = team_cohort_median(definition, team_season, cohort)
    return MISSING if median is None else format_stat_value(definition, median)


def _bars(team_season: TeamSeason) -> tuple[PercentileBar, ...]:
    """Return a percentile bar for each stat the team has a value for."""
    bars: list[PercentileBar] = []
    for key, definition in load_stat_definitions(PERCENTILE_STAT_KEYS).items():
        try:
            standing = stat_percentile(StatEntity.TEAM, team_season.pk, key, Cohort.FBS)
        except InvalidProfileQueryError:
            logger.warning("Percentile bar skipped for %s", key, exc_info=True)
            continue
        if standing is None:
            continue
        bars.append(
            PercentileBar(
                key=key,
                label=definition.short_label or definition.key,
                value=format_stat_value(definition, standing.value),
                percentile=standing.percentile,
                rank=standing.rank,
                cohort_size=standing.cohort_size,
                fbs_median=_median_text(definition, team_season, Cohort.FBS),
                conference_median=_median_text(
                    definition, team_season, Cohort.CONFERENCE
                ),
            )
        )
    return tuple(bars)


def _trend(
    team_season: TeamSeason,
    definition: StatDefinition,
    as_of: datetime | None,
    opponents: OpponentFilter | None = None,
) -> tuple[TrendChart, dict[int, float | None]]:
    """Build the chart payload and table for ``definition``, plus each game's value."""
    trend = team_trends(
        team_season.pk, [definition.key], as_of=as_of, opponents=opponents
    )[definition.key]
    labels = [f"Wk {p.week} {venue_prefix(p.venue)} {p.opponent}" for p in trend.points]
    name = definition.short_label or definition.key
    chart: dict[str, object] = {
        "labels": labels,
        "series": [
            {"label": f"{name}, game", "data": [p.game_value for p in trend.points]},
            {
                "label": f"{name}, season to date",
                "data": [p.to_date_value for p in trend.points],
            },
        ],
    }
    table = build_table(
        caption=f"{name} by week",
        columns=[
            Column(label="Game", frozen=True),
            Column(label="In game", numeric=True),
            Column(label="Season to date", numeric=True),
        ],
        rows=[
            [
                f"Wk {p.week} {venue_prefix(p.venue)} {p.opponent}",
                format_stat_value(definition, p.game_value),
                format_stat_value(definition, p.to_date_value),
            ]
            for p in trend.points
        ],
        empty_title="No games to chart yet",
        table_id="trend",
    )
    by_game = {p.game_id: p.game_value for p in trend.points}
    return TrendChart(stat_label=name, chart=chart, table=table), by_game


def _roster(team_season: TeamSeason) -> tuple[tuple[RosterEntry, ...], int]:
    """Return the season's players (cut at ``MAX_ROSTER``) and how many there are.

    Empty while player stats are off.
    """
    if not features.is_enabled("player_stats"):
        return (), 0
    seasons = PlayerSeason.objects.filter(team_season=team_season)
    total = seasons.count()
    rows = seasons.select_related("player").order_by("position", "player__name")[
        :MAX_ROSTER
    ]
    return (
        tuple(
            RosterEntry(
                name=row.player.name,
                position=row.position,
                jersey=row.jersey,
                href=player_url(row.player_id),
            )
            for row in rows
        ),
        total,
    )


def _link_params(year: int, scope: OpponentScope) -> dict[str, str | int]:
    """Return the query of a season link, keeping an active opponent filter."""
    params: dict[str, str | int] = {"season": year}
    if scope != OpponentScope.ALL:
        params["opponents"] = scope.value
    return params


def _season_links(
    team: Team,
    years: Sequence[int],
    current: int | None,
    scope: OpponentScope = OpponentScope.ALL,
) -> tuple[SeasonLink, ...]:
    """Return a link per season the team has, newest first."""
    base = team_path(team)
    return tuple(
        SeasonLink(
            year=year,
            href=f"{base}?{urlencode(_link_params(year, scope))}",
            current=year == current,
        )
        for year in years
    )


def parse_int(value: str | None) -> int | None:
    """Return ``value`` as an int, or None when it is not one."""
    try:
        return int(value) if value is not None and value != "" else None
    except ValueError:
        return None


def build_team_profile(
    pk: int, params: Mapping[str, str], *, as_of: datetime | None = None
) -> TeamProfile:
    """Build the profile of team ``pk`` from the query string ``params``.

    ``season`` picks the season (the latest the team has by default) and
    ``stat`` the trend stat; anything unknown falls back to the default.

    Raises:
        Http404: If there is no such team.
    """
    team = Team.objects.filter(pk=pk).first()
    if team is None:
        raise Http404("No such team")
    team_seasons = {
        ts.season_id: ts
        for ts in TeamSeason.objects.filter(team=team).select_related("conference")
    }
    years = sorted(team_seasons, reverse=True)
    year = parse_int(params.get("season"))
    if year not in team_seasons:
        year = years[0] if years else None
    logo_url = _logo_url(team)
    scope = parse_scope(params.get("opponents"))
    seasons = _season_links(team, years, year, scope)
    matchup_href = matchup_url(team.pk)
    if year is None:
        return TeamProfile(
            team=team,
            logo_url=logo_url,
            seasons=seasons,
            matchup_href=matchup_href,
            season=None,
            conference="",
            conference_id=None,
            classification="",
            record=MISSING,
            conference_record=MISSING,
            polls=(),
            bars=(),
            games=0,
            game_log=None,
            splits=(),
            trend_choices=(),
            trend=None,
            roster=(),
            roster_total=0,
        )

    team_season = team_seasons[year]
    choices = load_stat_definitions(TREND_STAT_KEYS)
    chosen_key = params.get("stat", "")
    if chosen_key not in choices:
        chosen_key = next(iter(choices), "")
    chosen = choices.get(chosen_key)

    opponents = OpponentFilter(
        scope=scope,
        season=year,
        conference_cfbd_id=(
            team_season.conference.cfbd_id if team_season.conference else None
        ),
        conference_name=team_season.conference.name if team_season.conference else "",
    )
    log = load_team_log(
        team_season.pk, [chosen_key] if chosen else [], as_of=as_of, opponents=opponents
    )
    trend: TrendChart | None = None
    game_values: dict[int, float | None] = {}
    if chosen is not None:
        trend, game_values = _trend(team_season, chosen, as_of, opponents)

    splitload_stat_definitions = load_stat_definitions(SPLIT_STAT_KEYS)
    splits: tuple[SplitSection, ...] = ()
    if splitload_stat_definitions and log.lines:
        table = team_splits(
            team_season.pk,
            list(splitload_stat_definitions),
            as_of=as_of,
            opponents=opponents,
        )
        splits = tuple(
            SplitSection(
                label=group.label,
                table=split_table(group, table.definitions),
            )
            for group in table.groups
        )
    roster, roster_total = _roster(team_season)
    conference_lines = [line for line in log.lines if line.conference_game]
    return TeamProfile(
        team=team,
        logo_url=logo_url,
        seasons=seasons,
        matchup_href=matchup_href,
        season=year,
        conference=team_season.conference.name if team_season.conference else "",
        conference_id=team_season.conference_id,
        classification=team_season.get_classification_display(),
        record=_record(log.lines) if log.lines else MISSING,
        conference_record=_record(conference_lines) if conference_lines else MISSING,
        polls=_poll_ranks(team_season),
        bars=_bars(team_season),
        games=len(log.lines),
        game_log=_game_log(log.lines, chosen, game_values),
        splits=splits,
        trend_choices=tuple(
            TrendChoice(key=k, label=d.short_label or k, selected=k == chosen_key)
            for k, d in choices.items()
        ),
        trend=trend,
        roster=roster,
        roster_total=roster_total,
        scope=scope.value,
        scope_choices=_scope_choices(scope),
        scope_summary=_scope_summary(scope, len(log.lines)),
        trend_key=chosen_key,
    )
