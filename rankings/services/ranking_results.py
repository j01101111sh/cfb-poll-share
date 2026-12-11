"""Compute a ranking's results and compare them with the polls.

The latest poll week uses season-to-date stats: every team's stored season
totals. Choosing an earlier week ranks the teams *as of* that week instead
(``rankings.services.as_of``): only games that kicked off before the week's
first kickoff count, built from game-level stats, so the ranking and the poll
describe the same moment. The week also chooses which poll release is compared.

A delta is the poll's rank minus the ranking's rank, so a positive number means
the ranking likes the team more than the poll does (``▲3``). A team the poll did
not rank is ``NR``. A poll with no release in the chosen week gives no deltas.

Page requests never call CFBD: everything here reads the local warehouse.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, override

from rankings.models import Aggregation, RankingConfig, StagePass
from rankings.services.as_of import compute_ranking_as_of, cutoff_for_week
from rankings.services.compute import compute_ranking, resolve_season
from rankings.services.formula import Formula, parse_formula
from rankings.services.game_filter import GameFilter
from rankings.services.game_points import (
    RuleSpec,
    compute_points_ranking,
    config_rules,
    rule_key,
)
from rankings.services.scoring import ScoringResult, StageSummary, TeamScore
from rankings.services.stage_config import config_specs
from rankings.services.stages import StageSpec, all_stat_keys, stage_key
from stats.models import (
    Poll,
    PollEntry,
    PollType,
    RatingSystem,
    SeasonType,
    StatDefinition,
    Team,
    TeamSeason,
)
from stats.services.ratings import SYSTEM_ORDER, RatingSnapshot, release_at_week

logger = logging.getLogger(__name__)

# Shown in the table in this order.
POLL_ORDER: tuple[str, ...] = (PollType.AP, PollType.COACHES, PollType.CFP)

# What the page says about a formula ranking when it is not as of a past week.
DEFAULT_BASIS = "Ranked on season-to-date stats."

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
    poll_types: tuple[str, ...] = ()

    @property
    def param(self) -> str:
        """Return the short form used in permalinks: ``10``, or ``postseason-1``."""
        if self.season_type == SeasonType.REGULAR:
            return str(self.week)
        return self.key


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
    # What the team is compared with, for the spoken description.
    subject: str = "the poll"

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
                return f"{self.amount} places above {self.subject}'s #{self.poll_rank}"
            case "down":
                return f"{-self.amount} places below {self.subject}'s #{self.poll_rank}"
            case "same":
                return f"same place as {self.subject}'s #{self.poll_rank}"
            case "not_ranked":
                return f"not ranked in {self.subject}"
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
class RatingCell:
    """A team's place in one computer rating, beside the ranking's own place.

    ``delta`` compares the rating's rank (by value) with the ranking's rank.
    ``value`` and ``rank`` are None when the system did not rate the team.
    """

    delta: PollDelta
    value: float | None = None
    rank: int | None = None


@dataclass(frozen=True, slots=True)
class RatingColumn:
    """A computer rating the table compares against, and the snapshot it uses.

    ``week_label`` names the week the snapshot is labelled with, which can be
    earlier than the poll week chosen when no newer snapshot was stored.
    """

    system: str
    name: str
    week_label: str

    @override
    def __str__(self) -> str:
        """Return the system and its snapshot week, such as ``SP+ (Week 4)``."""
        return f"{self.name} ({self.week_label})"


@dataclass(frozen=True, slots=True)
class ResultRow:
    """One ranked team, its score, and how it compares with each poll."""

    rank: int
    team_season_id: int
    team: str
    conference: str
    composite: float | None
    contributions: dict[str, float]
    imputed: tuple[str, ...]
    deltas: dict[str, PollDelta]
    # Formula rankings only: the team's value for each stat the formula reads.
    inputs: dict[str, float | None] = field(default_factory=dict)
    # A hand-ordered ranking has no score; its owner's note for the team rides here.
    note: str = ""
    # Computer ratings by system, only for systems with a snapshot at the chosen week.
    ratings: dict[str, RatingCell] = field(default_factory=dict)
    # Human-assisted rankings only: the base ranking's place, whether the team is
    # pinned, and the places gained (positive) or lost (negative) by hand.
    computed_rank: int | None = None
    pinned: bool = False
    moved: int | None = None


@dataclass(frozen=True, slots=True)
class PollColumn:
    """A poll the table compares against, and whether the chosen week has it."""

    poll_type: str
    name: str
    released: bool


@dataclass(frozen=True, slots=True)
class AsOfNote:
    """What the page says when the ranking is computed as of a past week.

    ``cutoff`` is the week's first kickoff (None when no game that week has a
    date, so there is nothing to cut at). ``unavailable`` holds the labels of
    stats left out because they have no game-level source.
    """

    week_label: str
    cutoff: datetime | None
    unavailable: tuple[str, ...]
    games_counted: int
    # True for a ranking with a game filter shown season to date: it is built
    # from box scores of every game played so far, with no cutoff.
    to_date: bool = False

    @property
    def has_games(self) -> bool:
        """Return True if any played game fed the ranking."""
        return self.games_counted > 0


@dataclass(frozen=True, slots=True)
class StageTop:
    """One stage of a multi-step ranking and its best teams, with school names."""

    name: str
    kind: str
    count: int
    rows: tuple[tuple[int, str, float], ...]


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
    # The one poll the view is limited to ("" for all), and whether any poll is stored.
    selected_poll: str = ""
    has_polls: bool = False
    # Set when the ranking is as of a past week; None means season-to-date.
    as_of: AsOfNote | None = None
    # One sentence on what the order is based on, shown above the table.
    basis: str = DEFAULT_BASIS
    # Computer ratings (SP+, FPI, ...) stored for the chosen week.
    rating_columns: tuple[RatingColumn, ...] = ()
    # True for a human-adjusted ranking: the table shows computed rank and places moved.
    adjusted: bool = False
    # Formula rankings: the canonical formula and the stats it reads, in order of use.
    formula: str = ""
    inputs: tuple[ComponentInfo, ...] = ()
    # Multi-step rankings: each stage's best teams, in stage order.
    stages: tuple[StageTop, ...] = ()
    # What the game filters (FBS-only, last N) do to this ranking, if any are on.
    filter_note: str = ""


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
                poll_types=tuple(p for p in POLL_ORDER if p in types),
            )
        )
    return tuple(weeks)


def poll_choices() -> tuple[tuple[str, str], ...]:
    """Return ``(value, label)`` for each poll the selector offers."""
    return tuple((t, str(PollType(t).label)) for t in POLL_ORDER)


def normalize_week(requested: str) -> str:
    """Return a week parameter as a week key: ``10`` means ``regular-10``."""
    requested = requested.strip().lower()
    return f"{SeasonType.REGULAR}-{requested}" if requested.isdigit() else requested


def parse_poll(requested: str) -> str:
    """Return ``requested`` if it names a stored poll type, else ``""`` (all polls)."""
    requested = requested.strip().lower()
    return requested if requested in POLL_ORDER else ""


def choose_week(weeks: tuple[PollWeek, ...], requested: str) -> PollWeek | None:
    """Return the requested week, or the latest one when it is unknown.

    ``requested`` may be a key (``regular-10``) or a bare regular-season number.
    """
    requested = normalize_week(requested)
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


def _rating_snapshots(
    season: int, week: PollWeek | None
) -> tuple[tuple[RatingColumn, ...], dict[str, RatingSnapshot]]:
    """Return the rating columns and snapshots in force at the chosen week.

    A system with no snapshot labelled at or before the week is left out, so a
    season with no ratings stored shows nothing extra.
    """
    if week is None:
        return (), {}
    columns: list[RatingColumn] = []
    snapshots: dict[str, RatingSnapshot] = {}
    for system in SYSTEM_ORDER:
        snapshot = release_at_week(season, system, week.season_type, week.week)
        if snapshot is None or not snapshot.entries:
            continue
        prefix = (
            "Postseason" if snapshot.season_type == SeasonType.POSTSEASON else "Week"
        )
        columns.append(
            RatingColumn(
                system=system,
                name=str(RatingSystem(system).label),
                week_label=f"{prefix} {snapshot.week}",
            )
        )
        snapshots[system] = snapshot
    return tuple(columns), snapshots


def _rating_cells(
    own_rank: int, team_season_id: int, snapshots: dict[str, RatingSnapshot]
) -> dict[str, RatingCell]:
    """Compare one team's rank with each rating snapshot."""
    cells: dict[str, RatingCell] = {}
    for system, snapshot in snapshots.items():
        subject = str(RatingSystem(system).label)
        entry = snapshot.entries.get(team_season_id)
        ranks = {team: e.rank for team, e in snapshot.entries.items()}
        delta = _delta(own_rank, ranks, team_season_id)
        cells[system] = RatingCell(
            delta=PollDelta(delta.kind, delta.poll_rank, delta.amount, subject),
            value=entry.value if entry else None,
            rank=entry.rank if entry else None,
        )
    return cells


def build_results(
    config: RankingConfig, requested_week: str = "", requested_poll: str = ""
) -> RankingResults:
    """Score ``config`` on season-to-date stats and compare it with the polls.

    ``requested_poll`` limits the view to one poll (``ap``, ``coaches`` or
    ``cfp``): only its weeks are offered and only its column is shown. An
    unknown poll or week falls back to all polls and the latest week.

    Scoring goes through ``compute_ranking``, so it is cached until the config
    or the season's data changes.
    """
    if config.is_manual:
        return _manual_results(config, requested_poll)
    season = resolve_season(config)
    formula = parse_formula(config.formula) if config.is_algebraic else None
    stored_components = (
        [] if formula else list(config.components.select_related("stat"))
    )
    stats = _formula_stats(formula)
    every_week = poll_weeks(season)
    selected_poll = parse_poll(requested_poll)
    weeks = tuple(
        w for w in every_week if not selected_poll or selected_poll in w.poll_types
    )
    week = choose_week(weeks, requested_week)
    ranks = _poll_ranks(season, week)
    columns = tuple(
        PollColumn(
            poll_type=poll_type,
            name=str(PollType(poll_type).label),
            released=poll_type in ranks,
        )
        for poll_type in POLL_ORDER
        if not selected_poll or poll_type == selected_poll
    )
    rules: tuple[RuleSpec, ...] = ()
    if config.is_points:
        rules = tuple(config_rules(config))
    stage_specs = config_specs(config) if config.is_staged else []
    if not stored_components and formula is None and not rules and not stage_specs:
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
            selected_poll=selected_poll,
            has_polls=bool(every_week),
        )

    as_of: AsOfNote | None = None
    result: ScoringResult | None
    latest = every_week[-1] if every_week else None
    is_past_week = week is not None and latest is not None and week.key != latest.key
    if config.is_points and week is not None and is_past_week:
        result, as_of = _points_as_of(config, season, week)
    elif config.is_points:
        result = compute_points_ranking(config).result
    elif (week is not None and is_past_week) or config.needs_game_level:
        # A game filter (FBS-only, last N) or recency weighting needs box scores,
        # so even the latest week is built from them (docs/game-filters.md).
        labels = (
            {key: stat.label for key, stat in stats.items()}
            if formula
            else _stage_stat_labels(stage_specs)
            if stage_specs
            else {c.stat.key: c.stat.label for c in stored_components}
        )
        result, as_of, available = _as_of_result(
            config, season, week if is_past_week else None, labels
        )
        stored_components = [c for c in stored_components if c.stat.key in available]
    else:
        result = compute_ranking(config).result
    if result is None:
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
            selected_poll=selected_poll,
            has_polls=bool(every_week),
            as_of=as_of,
        )
    # Scores are keyed by team id; polls are keyed by that team's season row.
    team_seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(
            season_id=season, team_id__in=[score.team_id for score in result.scores]
        ).select_related("team", "conference")
    }
    rating_columns, snapshots = _rating_snapshots(season, week)
    rows = tuple(_row(score, team_seasons, ranks, snapshots) for score in result.scores)
    infos = (
        _stage_infos(stage_specs, result)
        if stage_specs
        else tuple(
            ComponentInfo(
                key=rule_key(i),
                label=rule.description,
                short_label=rule.description,
                weight_share=result.weights[rule_key(i)],
            )
            for i, rule in enumerate(rules)
        )
        if config.is_points
        else tuple(
            ComponentInfo(
                key=c.stat.key,
                label=c.stat.label,
                short_label=c.stat.short_label,
                weight_share=result.weights[c.stat.key],
            )
            for c in stored_components
        )
    )
    inputs = tuple(
        ComponentInfo(
            key=key, label=stat.label, short_label=stat.short_label, weight_share=0.0
        )
        for key, stat in stats.items()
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
        selected_poll=selected_poll,
        has_polls=bool(every_week),
        as_of=as_of,
        rating_columns=rating_columns,
        formula=formula.canonical if formula else "",
        inputs=inputs if not (as_of and as_of.unavailable and formula) else (),
        stages=_stage_tops(result.stages),
        filter_note=GameFilter.from_config(config).describe(),
        basis=(
            _stages_basis(config, stage_specs)
            if stage_specs
            else _points_basis(config)
            if config.is_points
            else "Ranked by a formula: the higher the value, the better."
            if formula
            else DEFAULT_BASIS
        ),
    )


def _stage_stat_labels(specs: list[StageSpec]) -> dict[str, str]:
    """Return ``{stat key: label}`` for every stat any stage reads."""
    keys = all_stat_keys(specs)
    found = {s.key: s.label for s in StatDefinition.objects.filter(key__in=keys)}
    return {key: found.get(key, key) for key in keys}


def _stage_infos(
    specs: list[StageSpec], result: ScoringResult
) -> tuple[ComponentInfo, ...]:
    """Return the final stage's inputs as the columns of the table."""
    return tuple(
        ComponentInfo(
            key=stage_key(index),
            label=specs[index].name,
            short_label=specs[index].name,
            weight_share=result.weights.get(stage_key(index), 0.0),
        )
        for index, _weight in specs[-1].inputs
    )


def _stage_tops(stages: tuple[StageSummary, ...]) -> tuple[StageTop, ...]:
    """Attach school names to every stage's best teams."""
    team_ids = {team for stage in stages for team, _ in stage.top}
    schools = dict(Team.objects.filter(pk__in=team_ids).values_list("pk", "school"))
    return tuple(
        StageTop(
            name=stage.name,
            kind=stage.kind,
            count=stage.count,
            rows=tuple(
                (place, schools.get(team, "Unknown team"), score)
                for place, (team, score) in enumerate(stage.top, start=1)
            ),
        )
        for stage in stages
    )


def _stages_basis(config: RankingConfig, specs: list[StageSpec]) -> str:
    """Return the sentence that says how a multi-step ranking is scored."""
    names = ", ".join(spec.name for spec in specs[:-1])
    passes = "standardized scores" if config.stage_pass == StagePass.SCORE else "ranks"
    return (
        f"Built in {len(specs)} steps ({names}), combined by {specs[-1].name} "
        f"using each earlier stage's {passes}."
    )


def _points_basis(config: RankingConfig) -> str:
    """Return the sentence that says how a game-points ranking is scored."""
    unit = (
        "points per game played"
        if config.aggregation == Aggregation.PER_GAME
        else "total points"
    )
    return f"Teams earn points in each game from the owner's rules, ranked by {unit}."


def _points_as_of(
    config: RankingConfig, season: int, week: PollWeek
) -> tuple[ScoringResult | None, AsOfNote]:
    """Score a game-points ranking using only games before ``week`` began.

    A week with no dated game has no cutoff, so nothing is ranked rather than
    falling back to every game of the season.
    """
    cutoff = cutoff_for_week(season, week.season_type, week.week)
    if cutoff is None:
        return None, AsOfNote(week.label, None, (), 0)
    computed = compute_points_ranking(config, cutoff)
    return computed.result, AsOfNote(week.label, cutoff, (), computed.games_counted)


def _formula_stats(formula: Formula | None) -> dict[str, StatDefinition]:
    """Return the stat definitions a formula reads, by key, in order of use."""
    if formula is None:
        return {}
    found = {s.key: s for s in StatDefinition.objects.filter(key__in=formula.variables)}
    return {key: found[key] for key in formula.variables if key in found}


def _as_of_result(
    config: RankingConfig, season: int, week: PollWeek | None, labels: dict[str, str]
) -> tuple[ScoringResult | None, AsOfNote, set[str]]:
    """Score ``config`` as of ``week``; return the result, a note and the stat keys used.

    A ``week`` of None means season to date: every game played so far, used for a
    ranking with a game filter.

    ``labels`` names every stat the ranking reads. Stats with no game-level
    source are named in the note and left out of the keys returned. A week with
    no dated game has no cutoff, so nothing is ranked rather than falling back
    to season stats.
    """
    cutoff = (
        cutoff_for_week(season, week.season_type, week.week)
        if week is not None
        else None
    )
    if week is not None and cutoff is None:
        return None, AsOfNote(week.label, None, (), 0), set()
    computed = compute_ranking_as_of(config, cutoff)
    note = AsOfNote(
        week_label=week.label if week is not None else "season to date",
        cutoff=cutoff,
        unavailable=tuple(labels.get(key, key) for key in computed.unavailable),
        games_counted=computed.games_counted,
        to_date=week is None,
    )
    return computed.result, note, set(computed.available)


def _row(
    score: TeamScore,
    team_seasons: dict[int, TeamSeason],
    ranks: dict[str, dict[int, int]],
    snapshots: dict[str, RatingSnapshot],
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
        inputs=dict(score.inputs),
        ratings=_rating_cells(score.rank, team_season.pk, snapshots),
    )


def _conference_name(team_season: TeamSeason) -> str:
    """Return the team's conference name, or an empty string without one."""
    conference = team_season.conference
    return conference.name if conference is not None else ""


def _consensus_basis(config: RankingConfig, week_label: str, count: int) -> str:
    """Return the one-sentence basis of a consensus ranking."""
    # Imported here: the consensus service imports this module.
    from rankings.services.consensus import describe

    sources = ", ".join(
        s.label for s in config.consensus_sources.select_related("source")
    )
    return (
        f"Consensus of {sources} for {week_label}: {count} team{'s' if count != 1 else ''}. "
        f"{describe(config)}"
    )


def _manual_results(config: RankingConfig, requested_poll: str) -> RankingResults:
    """Show a hand-ordered ranking beside the polls of the week it is for.

    The order is the owner's, so there are no scores, components or exclusions.
    The week is fixed: the selector offers only that week, even when no poll was
    released in it (then every delta is a dash). Only the teams the owner
    ranked are listed, so a team the polls rank but the owner left out simply
    does not appear.
    """
    season = resolve_season(config)
    every_week = poll_weeks(season)
    selected_poll = parse_poll(requested_poll)
    stored = next((w for w in every_week if w.key == config.week_key), None)
    week = stored or PollWeek(
        key=config.week_key,
        season_type=config.week_season_type,
        week=config.week or 0,
        label=(
            f"{'Postseason' if config.week_season_type == SeasonType.POSTSEASON else 'Week'}"
            f" {config.week}"
        ),
        poll_names=(),
    )
    ranks = _poll_ranks(season, week)
    columns = tuple(
        PollColumn(
            poll_type=poll_type,
            name=str(PollType(poll_type).label),
            released=poll_type in ranks,
        )
        for poll_type in POLL_ORDER
        if not selected_poll or poll_type == selected_poll
    )
    rating_columns, snapshots = _rating_snapshots(season, week)
    entries = list(config.manual_entries.select_related("team"))
    team_seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(
            season_id=season, team_id__in=[e.team_id for e in entries]
        ).select_related("conference")
    }
    rows = tuple(
        ResultRow(
            rank=entry.position,
            team_season_id=team_seasons[entry.team_id].pk,
            team=entry.team.school,
            conference=_conference_name(team_seasons[entry.team_id]),
            composite=None,
            contributions={},
            imputed=(),
            deltas={
                poll_type: _delta(
                    entry.position,
                    ranks.get(poll_type),
                    team_seasons[entry.team_id].pk,
                )
                for poll_type in POLL_ORDER
            },
            note=entry.note,
            ratings=_rating_cells(
                entry.position, team_seasons[entry.team_id].pk, snapshots
            ),
            computed_rank=entry.computed_rank,
            pinned=entry.pinned,
            moved=(
                None
                if entry.computed_rank is None
                else entry.computed_rank - entry.position
            ),
        )
        for entry in entries
        if entry.team_id in team_seasons
    )
    count = len(rows)
    return RankingResults(
        season=season,
        components=(),
        rows=rows,
        excluded_count=0,
        warnings=(),
        weeks=(week,),
        selected_week=week,
        poll_columns=columns,
        max_contribution=0.0,
        selected_poll=selected_poll,
        has_polls=bool(every_week),
        basis=(
            _consensus_basis(config, week.label, count)
            if config.is_consensus
            else f"Computed order from {config.adjusted_from.title} for {week.label}, "
            f"adjusted by its owner: {count} team{'s' if count != 1 else ''}."
            if config.adjusted_from is not None
            else f"Hand-ordered by its owner for {week.label}: {count} "
            f"team{'s' if count != 1 else ''}, no stats involved."
        ),
        rating_columns=rating_columns,
        adjusted=config.is_adjusted,
    )
