"""The leaderboard query service: one typed answer for every leaderboard request.

A request names an entity (team or player), a season, the stats to show, the
cohort filters and a stat to sort by. The answer is one page of ranked rows.

Ranks and percentiles come from SQL window functions, so they cover the whole
filtered cohort and not just the rows on the page. A team search only hides
rows: it is applied after ranking, so it never changes a rank.

A page always costs three queries (stat definitions, ranked rows, and the
values of the shown stats) however many rows it holds.

Ranking rules:

- Rank 1 is always the best value, as ``StatDefinition.higher_is_better``
  defines it. ``direction`` only changes the order the rows are listed in, so
  a row's rank does not change when a table is re-sorted.
- Ties share a rank and leave a gap after them (1, 2, 2, 4).
- ``percentile`` runs from 0 (worst) to 100 (best) within the cohort.
- A qualifier (minimum sample) leaves out entities below it. With
  ``include_unqualified`` they are listed after the ranked rows instead, with
  no rank or percentile and ``qualified=False``. Ranks and percentiles cover
  only the qualified entities either way.
- Derived team stats (``derived_team_stats.EXPRESSIONS``) rank like stored
  ones: the same expression runs as SQL. A derived stat whose inputs are not
  stored per team season (points per game, which come from game results)
  cannot be ranked yet.
"""

import logging
import math
from dataclasses import dataclass, field
from typing import Any, Literal

from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    IntegerField,
    Max,
    OuterRef,
    Q,
    QuerySet,
    Sum,
    Value,
    When,
    Window,
)
from django.db.models.functions import PercentRank, Rank

from core.services.tables import SortDirection
from stats.models import (
    PlayerSeason,
    PlayerSeasonStat,
    StatDefinition,
    StatEntity,
    TeamSeason,
    TeamSeasonStat,
)
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    team_conference_strength,
)
from stats.services.derived_sql import derived_value, is_rankable
from stats.services.derived_team_stats import (
    CALCULATIONS,
    EXPRESSIONS,
    derive_team_stats,
    input_keys,
)
from stats.services.game_totals import GAME_KEYS, OPP_WIN_PCT_KEY, game_totals
from stats.services.opponent_adjusted import ADJUSTED_KEYS, adjusted_team_stats
from stats.services.opponent_filter import power_4_condition
from stats.services.strength_of_record import SOR_KEY, strength_of_record

logger = logging.getLogger(__name__)

# Qualifier stat key that means games played. A player's games are not stored,
# so they are counted from the games the player has box-score rows for.
PLAYER_GAMES_KEY = "player.games_played"

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 500

type EntityName = Literal["team", "player"]


class InvalidLeaderboardQueryError(ValueError):
    """Raised when a request cannot be answered as asked."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LeaderboardFilters:
    """Narrow the cohort that is ranked. Every field left None means no filter.

    ``classification`` is a ``Classification`` value such as ``fbs``. ``position``
    is a CFBD position code and only applies to players.
    """

    conference_id: int | None = None
    classification: str | None = None
    position: str | None = None
    # Limit to Power 4 teams for the query's season (see ``opponent_filter``).
    power_4: bool = False
    # Show only rows whose team school, mascot or abbreviation matches this text.
    # Unlike the other filters it does not narrow the cohort that is ranked.
    team_query: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class QualifierFilter:
    """Leave out entities whose ``stat_key`` value is below ``minimum``.

    Entities with no value for ``stat_key`` are left out too. Choosing the
    sample stat and the minimum is ``stats.services.qualifiers``' job.
    ``stat_key`` may be ``player.games_played`` for player leaderboards.
    """

    stat_key: str
    minimum: float


@dataclass(frozen=True, slots=True, kw_only=True)
class LeaderboardQuery:
    """Everything a leaderboard request can ask for.

    ``season`` is the season year. ``direction`` defaults to the best value
    first for the sort stat. ``stat_keys`` are the columns to return; the sort
    stat is always included.
    """

    entity: EntityName
    season: int
    sort_key: str
    stat_keys: tuple[str, ...] = ()
    filters: LeaderboardFilters = field(default_factory=LeaderboardFilters)
    qualifier: QualifierFilter | None = None
    include_unqualified: bool = False
    direction: SortDirection | None = None
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True, slots=True, kw_only=True)
class LeaderboardRow:
    """One ranked entity.

    ``entity_id`` is the ``TeamSeason`` id for teams and the ``PlayerSeason`` id
    for players. ``values`` maps each requested stat key to its value, or None
    when the entity has none. ``rank`` and ``percentile`` are None for an
    unqualified entity, which only appears when the query asks for them.
    """

    rank: int | None
    percentile: float | None
    entity_id: int
    name: str
    team: str
    conference: str
    position: str
    qualified: bool
    sort_value: float
    values: dict[str, float | None]


@dataclass(frozen=True, slots=True, kw_only=True)
class LeaderboardPage:
    """One page of a leaderboard, with what a table needs to describe it."""

    rows: tuple[LeaderboardRow, ...]
    stats: tuple[StatDefinition, ...]
    sort_stat: StatDefinition
    direction: SortDirection
    page: int
    page_size: int
    total: int

    @property
    def num_pages(self) -> int:
        """Return the number of pages, at least 1."""
        return max(1, math.ceil(self.total / self.page_size))


@dataclass(frozen=True, slots=True)
class _Paths:
    """ORM lookup paths for one entity's fact table."""

    owner: str  # the TeamSeason or PlayerSeason the fact belongs to
    team_season: str
    name: str
    position: str | None

    def ts(self, field: str) -> str:
        """Return the lookup of a ``TeamSeason`` field from the cohort's rows."""
        return f"{self.team_season}__{field}" if self.team_season else field


_PATHS: dict[str, _Paths] = {
    StatEntity.TEAM: _Paths(
        owner="team_season",
        team_season="team_season",
        name="team_season__team__school",
        position=None,
    ),
    StatEntity.PLAYER: _Paths(
        owner="player_season",
        team_season="player_season__team_season",
        name="player_season__player__name",
        position="player_season__position",
    ),
}

# Derived team stats are ranked over ``TeamSeason`` rows themselves, with the
# value annotated from a SQL expression, so every path starts at the team season.
_DERIVED_PATHS = _Paths(owner="pk", team_season="", name="team__school", position=None)


def _paths(query: LeaderboardQuery, sort_stat: StatDefinition) -> _Paths:
    """Return the lookup paths for the cohort the query ranks."""
    return _DERIVED_PATHS if sort_stat.is_derived else _PATHS[query.entity]


def _facts(entity: str) -> QuerySet[TeamSeasonStat] | QuerySet[PlayerSeasonStat]:
    """Return every stored stat value for the entity."""
    if entity == StatEntity.TEAM:
        return TeamSeasonStat.objects.all()
    return PlayerSeasonStat.objects.all()


def _validate(query: LeaderboardQuery) -> None:
    """Reject a request that is malformed before any query runs."""
    if query.entity not in _PATHS:
        raise InvalidLeaderboardQueryError(f"Unknown entity: {query.entity!r}.")
    if query.page < 1:
        raise InvalidLeaderboardQueryError("Page must be 1 or more.")
    if not 1 <= query.page_size <= MAX_PAGE_SIZE:
        raise InvalidLeaderboardQueryError(f"Page size must be 1 to {MAX_PAGE_SIZE}.")
    if query.filters.position is not None and query.entity != StatEntity.PLAYER:
        raise InvalidLeaderboardQueryError("Only player leaderboards have positions.")


def _load_definitions(query: LeaderboardQuery) -> dict[str, StatDefinition]:
    """Return the requested stat definitions by key, checking each is usable."""
    keys = {query.sort_key, *query.stat_keys}
    found = {d.key: d for d in StatDefinition.objects.filter(key__in=keys)}
    for key in sorted(keys):
        definition = found.get(key)
        if definition is None:
            raise InvalidLeaderboardQueryError(f"Unknown stat: {key}.")
        if definition.entity != query.entity:
            raise InvalidLeaderboardQueryError(f"{key} is not a {query.entity} stat.")
    sort_stat = found[query.sort_key]
    if sort_stat.is_derived and not is_rankable(sort_stat.key):
        raise InvalidLeaderboardQueryError(
            f"{sort_stat.key} is derived from data that is not stored per team "
            "season, so it cannot be ranked."
        )
    return found


def _cohort(query: LeaderboardQuery, sort_stat: StatDefinition) -> QuerySet[Any]:
    """Return the filtered cohort, each row carrying its sort ``value``."""
    paths = _paths(query, sort_stat)
    if sort_stat.is_derived:
        rows: QuerySet[Any] = TeamSeason.objects.annotate(
            value=derived_value(sort_stat.key, season=query.season)
        ).filter(value__isnull=False)
    else:
        rows = _facts(query.entity).filter(stat_definition=sort_stat)
    rows = rows.filter(**{paths.ts("season_id"): query.season})
    filters = query.filters
    if filters.conference_id is not None:
        rows = rows.filter(**{paths.ts("conference_id"): filters.conference_id})
    if filters.power_4:
        rows = rows.filter(power_4_condition(query.season, paths.ts("")))
    if filters.classification is not None:
        rows = rows.filter(**{paths.ts("classification"): filters.classification})
    if filters.position is not None and paths.position is not None:
        rows = rows.filter(**{paths.position: filters.position})
    if query.qualifier is not None:
        rows = rows.annotate(qualified=_meets_qualifier(query, query.qualifier, paths))
        if not query.include_unqualified:
            rows = rows.filter(qualified=True)
    return rows


def _matches_search(team_query: str, paths: _Paths) -> Q:
    """Return the condition that is true when the row's team matches the search."""
    return (
        Q(**{paths.ts("team__school__icontains"): team_query})
        | Q(**{paths.ts("team__mascot__icontains"): team_query})
        | Q(**{paths.ts("team__abbreviation__istartswith"): team_query})
    )


def _meets_qualifier(
    query: LeaderboardQuery, qualifier: QualifierFilter, paths: _Paths
) -> Exists:
    """Return an expression that is true when the entity meets the minimum.

    The sample stat is a stored fact of the same team or player season the
    cohort row stands for, which ``paths.owner`` names.
    """
    if qualifier.stat_key == PLAYER_GAMES_KEY:
        if query.entity != StatEntity.PLAYER:
            raise InvalidLeaderboardQueryError(
                f"{qualifier.stat_key} is a player stat."
            )
        played = (
            PlayerSeason.objects.annotate(
                games=Count("game_stats__game", distinct=True)
            )
            .filter(games__gte=qualifier.minimum)
            .filter(pk=OuterRef(paths.owner))
        )
        return Exists(played)
    sample = _facts(query.entity).filter(
        stat_definition__key=qualifier.stat_key,
        value__gte=qualifier.minimum,
        **{_PATHS[query.entity].owner: OuterRef(paths.owner)},
    )
    return Exists(sample)


def _ranked_rows(
    query: LeaderboardQuery, sort_stat: StatDefinition, direction: SortDirection
) -> list[dict[str, Any]]:
    """Run the one ranking query and return the requested page as dicts."""
    paths = _paths(query, sort_stat)
    best_first = F("value").desc() if sort_stat.higher_is_better else F("value").asc()
    worst_first = F("value").asc() if sort_stat.higher_is_better else F("value").desc()
    shown_first = F("value").desc() if direction == "descending" else F("value").asc()
    start = (query.page - 1) * query.page_size
    cohort = _cohort(query, sort_stat)
    if query.qualifier is None:
        # No qualifier: everyone is ranked, in one partition.
        partition: list[F] = []
        order = (shown_first, paths.name, "pk")
        qualified: dict[str, Any] = {"qualified": Value(True)}
    else:
        # Rank within the qualified rows only, and list them first.
        partition = [F("qualified")]
        order = (F("qualified").desc(), shown_first, paths.name, "pk")
        qualified = {}
    # The search must not narrow the windows below, and a plain filter would
    # (WHERE runs before window functions). Filtering on a window makes Django
    # filter outside the ranked subquery, so the flag is read through a window
    # over the row alone.
    total_size: Window = Window(Count("pk"))
    search: dict[str, Any] = {}
    if query.filters.team_query:
        matches = Case(
            When(_matches_search(query.filters.team_query, paths), then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
        search = {"matched": Window(Max(matches), partition_by=[F("pk")])}
        total_size = Window(Sum(matches))
    # A team row is named by its school. Django drops one of two identical
    # columns when it wraps a window filter, so the school is selected once.
    team_name = paths.ts("team__school")
    team_column: dict[str, Any] = (
        {"team_name": F(team_name)} if team_name != paths.name else {}
    )
    rows = (
        cohort.annotate(
            **qualified,
            rank=Window(Rank(), partition_by=partition, order_by=best_first),
            pct=Window(PercentRank(), partition_by=partition, order_by=worst_first),
            cohort_size=Window(Count("pk"), partition_by=partition),
            total_size=total_size,
            **search,
        )
        .filter(**dict.fromkeys(search, 1))
        .order_by(*order)
        .values(
            "rank",
            "pct",
            "cohort_size",
            "total_size",
            "qualified",
            "value",
            entity_id=F(paths.owner),
            name=F(paths.name),
            **team_column,
            conference_name=F(paths.ts("conference__name")),
            **({"position": F(paths.position)} if paths.position is not None else {}),
        )[start : start + query.page_size]
    )
    return list(rows)


def _page_values(
    query: LeaderboardQuery,
    owner_ids: list[int],
    columns: tuple[StatDefinition, ...],
) -> dict[int, dict[str, float | None]]:
    """Return each shown entity's value for every column, in one query.

    Derived team stats need their inputs, so when any column is derived every
    stored stat of the shown teams is read and the derivations run in Python.
    """
    if not owner_ids:
        return {}
    paths = _PATHS[query.entity]
    wanted = {c.key for c in columns}
    derived = wanted & CALCULATIONS.keys()
    facts = _facts(query.entity).filter(**{f"{paths.owner}_id__in": owner_ids})
    if not derived:
        facts = facts.filter(stat_definition__key__in=wanted)
    stored: dict[int, dict[str, float]] = {owner: {} for owner in owner_ids}
    for owner, key, value in facts.values_list(
        f"{paths.owner}_id", "stat_definition__key", "value"
    ):
        stored[owner][key] = value
    result: dict[int, dict[str, float | None]] = {}
    # Points and games come from game results, read once for the shown teams.
    needs_games = any(input_keys(EXPRESSIONS[key]) & GAME_KEYS for key in derived)
    games = (
        game_totals(
            team_season_ids=owner_ids,
            include_opponents=any(
                OPP_WIN_PCT_KEY in input_keys(EXPRESSIONS[key]) for key in derived
            ),
        )
        if needs_games
        else {}
    )
    # Strength of record is worked out per season, then looked up per team.
    records = (
        strength_of_record(query.season)
        if query.entity == "team" and SOR_KEY in wanted
        else {}
    )
    strengths = (
        team_conference_strength(query.season)
        if query.entity == "team" and CONFERENCE_STRENGTH_KEY in wanted
        else {}
    )
    adjusted = (
        adjusted_team_stats(query.season, sorted(wanted & ADJUSTED_KEYS))
        if query.entity == "team" and wanted & ADJUSTED_KEYS
        else {}
    )
    for owner, values in stored.items():
        inputs = {**values, **games.get(owner, {})}
        combined = {**values, **derive_team_stats(inputs)} if derived else values
        if owner in records:
            combined[SOR_KEY] = records[owner]
        if owner in strengths:
            combined[CONFERENCE_STRENGTH_KEY] = strengths[owner]
        combined.update(adjusted.get(owner, {}))
        result[owner] = {key: combined.get(key) for key in wanted}
    return result


def run_leaderboard(query: LeaderboardQuery) -> LeaderboardPage:
    """Answer a leaderboard request with one ranked page.

    Raises ``InvalidLeaderboardQueryError`` for an unknown or mismatched stat, a
    derived sort stat, a bad page, or a filter that does not fit the entity.
    """
    _validate(query)
    definitions = _load_definitions(query)
    sort_stat = definitions[query.sort_key]
    direction: SortDirection = query.direction or (
        "descending" if sort_stat.higher_is_better else "ascending"
    )
    columns = tuple(
        sorted(definitions.values(), key=lambda d: (d.key != query.sort_key, d.key))
    )
    raw = _ranked_rows(query, sort_stat, direction)
    values = _page_values(query, [int(r["entity_id"]) for r in raw], columns)

    rows = tuple(
        LeaderboardRow(
            rank=int(r["rank"]) if r["qualified"] else None,
            # A cohort of one has no one to compare with; call it the best.
            percentile=(
                None
                if not r["qualified"]
                else 100.0
                if int(r["cohort_size"]) == 1
                else round(float(r["pct"]) * 100, 1)
            ),
            entity_id=int(r["entity_id"]),
            name=str(r["name"]),
            team=str(r.get("team_name", r["name"])),
            conference=str(r["conference_name"] or ""),
            position=str(r.get("position", "")),
            qualified=bool(r["qualified"]),
            sort_value=float(r["value"]),
            values=values[int(r["entity_id"])],
        )
        for r in raw
    )
    total = int(raw[0]["total_size"]) if raw else 0
    if not raw and query.page > 1:
        # A page past the end carries no window total, so count the cohort.
        listed = _cohort(query, sort_stat)
        if query.filters.team_query:
            paths = _paths(query, sort_stat)
            listed = listed.filter(_matches_search(query.filters.team_query, paths))
        total = listed.count()
    logger.debug(
        "Leaderboard %s %s by %s: page %d, %d rows of %d",
        query.entity,
        query.season,
        query.sort_key,
        query.page,
        len(rows),
        total,
    )
    return LeaderboardPage(
        rows=rows,
        stats=columns,
        sort_stat=sort_stat,
        direction=direction,
        page=query.page,
        page_size=query.page_size,
        total=total,
    )
