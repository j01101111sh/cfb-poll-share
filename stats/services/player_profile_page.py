"""Everything the player profile page shows for one player and season (E11-03).

The page follows the team profile (``team_profile_page``) and is built from the
E11-01 query services; nothing here calls CFBD or stores a derived value. Games
are counted as of now, so only results that have happened appear.

The stats shown depend on the player's position: the leaderboard tab a position
starts on (``POSITION_TABS``) names them, so a quarterback sees passing stats.
Each stat gets a percentile bar against the position-group cohort, which drops
players below the stat's minimum sample (``qualifiers``). A player below it gets
a greyed-out line with the reason instead of a bar. Game log, splits and the
trend use only counting stats: a rate or a season long has no meaningful
per-game average.

Query cost: the player, seasons and header are a handful of queries; each
qualified bar costs 4, and the log, splits and trend cost 4 each.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Count
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from core.services.tables import Column, Table, build_table
from stats.models import (
    Player,
    PlayerGameStat,
    PlayerSeason,
    PlayerSeasonStat,
    SampleBasis,
    StatDefinition,
    StatEntity,
)
from stats.services.game_links import game_link
from stats.services.leaderboard import PLAYER_GAMES_KEY
from stats.services.leaderboard_tabs import LeaderboardTab, get_player_tab
from stats.services.profile_games import (
    GameLine,
    InvalidProfileQueryError,
    load_player_log,
)
from stats.services.profile_percentile import (
    Cohort,
    position_group,
    stat_percentile,
)
from stats.services.profile_splits import player_splits
from stats.services.profile_trends import player_trends
from stats.services.qualifiers import resolve_qualifier
from stats.services.stat_format import MISSING, format_stat_value
from stats.services.team_codes import team_path
from stats.services.team_logos import logo_file
from stats.services.team_profile_page import (
    SeasonLink,
    SplitSection,
    TrendChart,
    TrendChoice,
    load_stat_definitions,
    parse_int,
    split_table,
    venue_prefix,
)

logger = logging.getLogger(__name__)

# Most stats in the game log and the splits; the trend can show any of them.
MAX_LOG_STATS = 4

# Class year as a label; CFBD counts years of eligibility used.
CLASS_YEARS: dict[int, str] = {1: "Freshman", 2: "Sophomore", 3: "Junior", 4: "Senior"}


@dataclass(frozen=True, slots=True, kw_only=True)
class StatBar:
    """One stat's value and, when it qualifies, where it stands in the cohort.

    ``percentile`` is None for a stat that is greyed out; ``note`` then says
    why (the minimum sample, or that there is no cohort).
    """

    key: str
    label: str
    value: str
    percentile: float | None
    rank: int | None
    cohort_size: int | None
    note: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PlayerProfile:
    """The page's content. ``season`` is None for a player with no stored season."""

    player: Player
    season: int | None
    team_name: str
    team_href: str | None
    logo_url: str | None
    position: str
    jersey: str
    class_year: str
    seasons: tuple[SeasonLink, ...]
    cohort_label: str
    bars: tuple[StatBar, ...]
    games: int
    game_log: Table | None
    splits: tuple[SplitSection, ...]
    trend_choices: tuple[TrendChoice, ...]
    trend: TrendChart | None


def _countable(definition: StatDefinition) -> bool:
    """Return whether ``definition`` has a meaningful per-game average."""
    return not definition.is_rate and not definition.key.endswith("_long")


def _class_year(value: int | None) -> str:
    """Return the class year as a word, or a dash when CFBD lists none."""
    if value is None:
        return MISSING
    return CLASS_YEARS.get(value, f"Year {value}")


def _sample_values(
    player_season: PlayerSeason, keys: Sequence[str]
) -> dict[str, float]:
    """Return the player's sample for each of ``keys``, games played included."""
    stored = [key for key in keys if key != PLAYER_GAMES_KEY]
    values: dict[str, float] = dict(
        PlayerSeasonStat.objects.filter(
            player_season=player_season, stat_definition__key__in=stored
        ).values_list("stat_definition__key", "value")
    )
    if PLAYER_GAMES_KEY in keys:
        played = PlayerGameStat.objects.filter(player_season=player_season).aggregate(
            games=Count("game", distinct=True)
        )["games"]
        values[PLAYER_GAMES_KEY] = float(played)
    return values


def _bars(
    player_season: PlayerSeason, tab: LeaderboardTab, cohort: Cohort
) -> tuple[StatBar, ...]:
    """Return a bar, or a greyed line, for each of the position's stats."""
    definitions = load_stat_definitions(tab.stat_keys)
    rules = {
        key: resolve_qualifier(d, player_season.season_id)
        for key, d in definitions.items()
    }
    sample_keys: set[str] = set()
    for rule in rules.values():
        if rule is not None:
            sample_keys.add(rule.qualifier.stat_key)
    own = _sample_values(player_season, [*definitions, *sorted(sample_keys)])
    bars: list[StatBar] = []
    for key, definition in definitions.items():
        value = own.get(key)
        if value is None:
            continue
        label = definition.short_label or key
        shown = format_stat_value(definition, value)
        rule = rules[key]
        if rule is not None:
            have = own.get(rule.qualifier.stat_key, 0.0)
            if have < rule.minimum:
                unit = SampleBasis(rule.basis).label.lower()
                bars.append(
                    StatBar(
                        key=key,
                        label=label,
                        value=shown,
                        percentile=None,
                        rank=None,
                        cohort_size=None,
                        note=f"Needs {rule.minimum} {unit}; has {have:,.0f}.",
                    )
                )
                continue
        try:
            standing = stat_percentile(
                StatEntity.PLAYER,
                player_season.pk,
                key,
                cohort,
                rule.qualifier if rule else None,
            )
        except InvalidProfileQueryError:
            logger.warning("Percentile bar skipped for %s", key, exc_info=True)
            continue
        if standing is None:
            bars.append(
                StatBar(
                    key=key,
                    label=label,
                    value=shown,
                    percentile=None,
                    rank=None,
                    cohort_size=None,
                    note="No FBS cohort to compare with.",
                )
            )
            continue
        bars.append(
            StatBar(
                key=key,
                label=label,
                value=shown,
                percentile=standing.percentile,
                rank=standing.rank,
                cohort_size=standing.cohort_size,
                note="",
            )
        )
    return tuple(bars)


def _game_log(
    lines: Sequence[GameLine], definitions: Sequence[StatDefinition]
) -> Table:
    """Lay the season's games out as a table, a column per counting stat.

    A stat the player did not record in a game reads 0, the same rule the
    splits and the trend use.
    """
    columns = [
        Column(label="Wk", frozen=True),
        Column(label="Opponent", frozen=True),
        Column(label="Date"),
        Column(label="Result"),
        *(Column(label=d.short_label or d.key, numeric=True) for d in definitions),
    ]
    rows: list[list[object]] = [
        [
            line.week,
            game_link(line.game_id, f"{venue_prefix(line.venue)} {line.opponent}"),
            timezone.localtime(line.start_date).strftime("%b %-d")
            if line.start_date
            else MISSING,
            f"{line.result.value[0].upper()} {line.points_for}-{line.points_against}",
            *(format_stat_value(d, line.values.get(d.key, 0.0)) for d in definitions),
        ]
        for line in lines
    ]
    return build_table(
        caption="Game log",
        columns=columns,
        rows=rows,
        empty_title="No games played yet",
        empty_message="Games appear once the player has a box score.",
        table_id="game-log",
    )


def _trend(
    player_season: PlayerSeason, definition: StatDefinition, as_of: datetime | None
) -> TrendChart:
    """Build the chart payload and table for ``definition``."""
    trend = player_trends(player_season.pk, [definition.key], as_of=as_of)[
        definition.key
    ]
    labels = [f"Wk {p.week} {venue_prefix(p.venue)} {p.opponent}" for p in trend.points]
    name = definition.short_label or definition.key
    chart: dict[str, object] = {
        "labels": labels,
        "series": [
            {"label": f"{name}, game", "data": [p.game_value for p in trend.points]},
            {
                "label": f"{name}, per game to date",
                "data": [p.to_date_value for p in trend.points],
            },
        ],
    }
    table = build_table(
        caption=f"{name} by week",
        columns=[
            Column(label="Game", frozen=True),
            Column(label="In game", numeric=True),
            Column(label="Per game to date", numeric=True),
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
    return TrendChart(stat_label=name, chart=chart, table=table)


def _season_links(
    player: Player, years: Sequence[int], current: int | None
) -> tuple[SeasonLink, ...]:
    """Return a link per season the player has, newest first."""
    base = reverse("stats:player-profile", kwargs={"pk": player.pk})
    return tuple(
        SeasonLink(
            year=year,
            href=f"{base}?{urlencode({'season': year})}",
            current=year == current,
        )
        for year in years
    )


def build_player_profile(
    pk: int, params: Mapping[str, str], *, as_of: datetime | None = None
) -> PlayerProfile:
    """Build the profile of player ``pk`` from the query string ``params``.

    ``season`` picks the season (the latest the player has by default) and
    ``stat`` the trend stat; anything unknown falls back to the default.

    Raises:
        Http404: If there is no such player.
    """
    player = Player.objects.filter(pk=pk).first()
    if player is None:
        raise Http404("No such player")
    # A transfer has two rows in one season; the later row (the new team) wins.
    by_year: dict[int, PlayerSeason] = {}
    for row in (
        PlayerSeason.objects.filter(player=player)
        .select_related("team_season__team", "team_season__conference")
        .order_by("pk")
    ):
        by_year[row.season_id] = row
    years = sorted(by_year, reverse=True)
    year = parse_int(params.get("season"))
    if year not in by_year:
        year = years[0] if years else None
    seasons = _season_links(player, years, year)
    if year is None:
        return PlayerProfile(
            player=player,
            season=None,
            team_name="",
            team_href=None,
            logo_url=None,
            position="",
            jersey=MISSING,
            class_year=MISSING,
            seasons=seasons,
            cohort_label="",
            bars=(),
            games=0,
            game_log=None,
            splits=(),
            trend_choices=(),
            trend=None,
        )

    player_season = by_year[year]
    team = player_season.team_season.team
    tab = get_player_tab(None, player_season.position)
    group = position_group(player_season.position)
    cohort = Cohort.FBS if group is None else Cohort.POSITION_GROUP
    countable = {
        key: d
        for key, d in load_stat_definitions(tab.stat_keys).items()
        if _countable(d)
    }
    choices = countable
    chosen_key = params.get("stat", "")
    if chosen_key not in choices:
        chosen_key = next(iter(choices), "")
    chosen = choices.get(chosen_key)
    shown = tuple(countable.values())[:MAX_LOG_STATS]

    log = load_player_log(player_season.pk, [d.key for d in shown], as_of=as_of)
    splits: tuple[SplitSection, ...] = ()
    if shown and log.lines:
        table = player_splits(player_season.pk, [d.key for d in shown], as_of=as_of)
        splits = tuple(
            SplitSection(label=g.label, table=split_table(g, table.definitions))
            for g in table.groups
        )
    return PlayerProfile(
        player=player,
        season=year,
        team_name=team.school,
        team_href=team_path(team),
        logo_url=(
            reverse("stats:team-logo", kwargs={"cfbd_id": team.cfbd_id})
            if logo_file(team) is not None
            else None
        ),
        position=player_season.position or MISSING,
        jersey=f"#{player_season.jersey}"
        if player_season.jersey is not None
        else MISSING,
        class_year=_class_year(player_season.class_year),
        seasons=seasons,
        cohort_label=(
            "Against all FBS players"
            if group is None
            else f"Against FBS {group} players"
        ),
        bars=_bars(player_season, tab, cohort),
        games=len(log.lines),
        game_log=_game_log(log.lines, shown),
        splits=splits,
        trend_choices=tuple(
            TrendChoice(key=k, label=d.short_label or k, selected=k == chosen_key)
            for k, d in choices.items()
        ),
        trend=_trend(player_season, chosen, as_of) if chosen else None,
    )
