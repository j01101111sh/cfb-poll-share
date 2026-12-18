"""Demo rankings of every mode, visibility and kind.

Each ranking is found by its owner and title, so a rerun changes nothing. They
are built through the same services the pages use (templates, the builder
saves, consensus, adjusted, forking, the group poll), so every row is one a
member could have made.
"""

import logging
from dataclasses import dataclass, field
from decimal import Decimal

from accounts.models import User
from core.services.dev_community.demo_season import (
    DemoSeason,
    fbs_team_seasons,
)
from core.services.dev_community.users import AVA, BEN, CLEO, DAN
from rankings.models import (
    Cohort,
    CombineMethod,
    Comparison,
    Mode,
    RankingConfig,
    RuleKind,
    SourceKind,
    UnrankedRule,
    Visibility,
)
from rankings.services import (
    adjusted,
    builder,
    consensus,
    forking,
    group_poll,
    manual,
    points_scheme,
    stage_builder,
)
from rankings.services.ranking_results import PollWeek, poll_weeks
from rankings.services.ranking_templates import create_from_template
from rankings.services.stages import KIND_COMBINE, KIND_STATS
from stats.models import PollEntry, PollType, StatDefinition, Team, TeamGameStat

logger = logging.getLogger(__name__)

# The recipe the demo models are classified from (box-score stats only).
MODEL_RECIPE_TITLE = "Ground game and defense"
POINTS_MODEL_TITLE = "Win points"
# Stats the demo models may use, best first; only those with per-game rows count.
GROUND_STATS = ("team.total_yards", "team.rushing_yards", "team.turnovers_lost")


@dataclass(slots=True)
class RankingSet:
    """The demo rankings other seeds build on, by role."""

    all: list[RankingConfig] = field(default_factory=list)
    model_recipe: RankingConfig | None = None
    points_recipe: RankingConfig | None = None
    ballots: dict[str, RankingConfig] = field(default_factory=dict)


def _existing(owner: User, title: str) -> RankingConfig | None:
    """Return the owner's ranking called ``title``, if the seed made it before."""
    return RankingConfig.objects.filter(owner=owner, title=title).first()


def _game_stat_weights(season: DemoSeason) -> dict[str, str]:
    """Return weight 1 for each of ``GROUND_STATS`` that has per-game rows.

    A model scores teams from box scores at a past moment, so a stat with only
    season totals would contribute nothing.
    """
    have = set(
        TeamGameStat.objects.filter(
            game__season_id=season.year, stat_definition__key__in=GROUND_STATS
        )
        .values_list("stat_definition__key", flat=True)
        .distinct()
    )
    return {key: "1" for key in GROUND_STATS if key in have}


def _stat(key: str) -> StatDefinition | None:
    """Return the stat definition ``key``, or None when it is not seeded."""
    return StatDefinition.objects.filter(key=key).first()


def _rows(weights: dict[str, str]) -> list[builder.ComponentRow]:
    """Return builder rows for the stats that exist, with their weights."""
    rows: list[builder.ComponentRow] = []
    for key, weight in weights.items():
        stat = _stat(key)
        if stat is not None:
            rows.append(
                builder.ComponentRow(
                    stat=stat, raw_weight=weight, weight=Decimal(weight)
                )
            )
    return rows


def _formula(
    owner: User,
    season: DemoSeason,
    title: str,
    weights: dict[str, str],
    visibility: str,
    **options: object,
) -> RankingConfig | None:
    """Create a weighted-stats ranking, or return the one already made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    rows = _rows(weights)
    if not rows:
        logger.warning("No stats for ranking %r; skipped", title)
        return None
    config = RankingConfig(
        title=title, season_id=season.year, visibility=visibility, **options
    )
    return builder.save_ranking(config, owner, rows)


def _template(
    owner: User, season: DemoSeason, key: str, title: str, visibility: str
) -> RankingConfig | None:
    """Create a ranking from a template, or return the one already made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    config = create_from_template(owner, key, title=title)
    config.season_id = season.year
    config.visibility = visibility
    config.save()
    return config


def _latest_week(season: DemoSeason) -> PollWeek | None:
    """Return the newest poll week of the season, or None without polls."""
    weeks = poll_weeks(season.year)
    return weeks[-1] if weeks else None


def _order(season: DemoSeason, week: PollWeek | None, offset: int) -> list[Team]:
    """Return up to 12 teams for a hand-made order.

    The week's AP poll order when it exists (rotated by ``offset`` so two
    members disagree), otherwise FBS teams by name.
    """
    teams: list[Team] = []
    if week is not None:
        entries = (
            PollEntry.objects.filter(
                poll__season_id=season.year,
                poll__season_type=week.season_type,
                poll__week=week.week,
                poll__poll_type=PollType.AP,
            )
            .select_related("team_season__team")
            .order_by("rank")
        )
        teams = [e.team_season.team for e in entries]
    if len(teams) < 6:
        teams = [ts.team for ts in fbs_team_seasons(season)]
    teams = teams[:12]
    if offset and len(teams) > 3:
        teams = teams[offset:] + teams[:offset]
    return teams


def _manual(
    owner: User,
    season: DemoSeason,
    title: str,
    week: PollWeek | None,
    offset: int,
    visibility: str,
) -> RankingConfig | None:
    """Create a hand-ordered ranking for ``week``, or return the one already made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    teams = _order(season, week, offset)
    if not teams or week is None:
        return None
    config = RankingConfig(
        title=title,
        season_id=season.year,
        visibility=visibility,
        mode=Mode.MANUAL,
        week_season_type=week.season_type,
        week=week.week,
    )
    rows = [
        manual.ManualRow(team=team, note=f"Hand-picked, number {i}")
        for i, team in enumerate(teams, start=1)
    ]
    return manual.save_manual_ranking(config, owner, rows)


def _points(
    owner: User,
    season: DemoSeason,
    title: str,
    rules: list[points_scheme.RuleRow],
    visibility: str,
) -> RankingConfig | None:
    """Create a game-points ranking, or return the one already made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    problems = points_scheme.row_errors(rules)
    if problems:
        logger.warning("Points ranking %r skipped: %s", title, problems)
        return None
    config = RankingConfig(
        title=title,
        season_id=season.year,
        visibility=visibility,
        mode=Mode.POINTS,
        cohort=Cohort.FBS_FCS,
    )
    return points_scheme.save_points_ranking(config, owner, rules)


def _staged(
    owner: User,
    season: DemoSeason,
    title: str,
    rows: list[stage_builder.StageRow],
    visibility: str,
) -> RankingConfig | None:
    """Create a multi-step ranking, or return the one already made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    _specs, problems = stage_builder.build_specs(rows)
    if problems:
        logger.warning("Staged ranking %r skipped: %s", title, problems)
        return None
    config = RankingConfig(
        title=title,
        season_id=season.year,
        visibility=visibility,
        mode=Mode.STAGED,
    )
    return stage_builder.save_stage_ranking(config, owner, rows)


def _stats_stage(name: str, weights: dict[str, str]) -> stage_builder.StageRow:
    """Return a stats stage over the stats that exist."""
    terms = [
        stage_builder.TermRow(ref=key, raw_weight=weight, weight=Decimal(weight))
        for key, weight in weights.items()
        if _stat(key) is not None
    ]
    return stage_builder.StageRow(kind=KIND_STATS, name=name, terms=terms)


def _combine_stage(name: str, inputs: dict[int, str]) -> stage_builder.StageRow:
    """Return a combine stage over earlier stages (by index)."""
    terms = [
        stage_builder.TermRow(ref=str(index), raw_weight=weight, weight=Decimal(weight))
        for index, weight in inputs.items()
    ]
    return stage_builder.StageRow(kind=KIND_COMBINE, name=name, terms=terms)


def _consensus(
    owner: User,
    season: DemoSeason,
    title: str,
    week: PollWeek | None,
    sources: list[consensus.SourceRow],
    method: str,
    visibility: str,
) -> RankingConfig | None:
    """Create a consensus ranking of polls and rankings, or return the one made."""
    found = _existing(owner, title)
    if found is not None:
        return found
    if week is None:
        return None
    config = RankingConfig(
        title=title,
        season_id=season.year,
        visibility=visibility,
        mode=Mode.MANUAL,
        week_season_type=week.season_type,
        week=week.week,
        combine_method=method,
        unranked_rule=UnrankedRule.PLACEHOLDER,
    )
    return consensus.save_consensus(owner, config, sources)


def _adjusted(
    owner: User, base: RankingConfig | None, week: PollWeek | None
) -> RankingConfig | None:
    """Make an adjusted copy of ``base`` with one team moved, or return it."""
    if base is None or week is None:
        return None
    title = f"{base.title} (adjusted)"[:120]
    found = _existing(owner, title)
    if found is not None:
        return found
    config = adjusted.create_adjusted(owner, base, week.key)
    rows = adjusted.stored_rows(config)
    if len(rows) >= 3:
        rows[1], rows[2] = rows[2], rows[1]
        rows[2].note = "Moved down: schedule was soft."
        rows[0].pinned = True
    adjusted.save_adjusted(config, owner, rows, max_move=3)
    config.visibility = Visibility.INSTANCE_PUBLIC
    config.save()
    return config


def _fork(user: User, source: RankingConfig | None, title: str) -> RankingConfig | None:
    """Fork ``source`` for ``user`` so lineage shows, or return the fork made."""
    if source is None:
        return None
    found = RankingConfig.objects.filter(owner=user, forked_from=source).first()
    if found is not None:
        return found
    fork = forking.fork_ranking(user, source)
    fork.title = title
    fork.visibility = Visibility.INSTANCE_PUBLIC
    fork.save()
    return fork


def _group_poll(
    season: DemoSeason, week: PollWeek | None, ballots: dict[str, RankingConfig]
) -> None:
    """Designate each member's hand-ordered ranking as a ballot and publish."""
    if week is None:
        return
    for user in User.objects.filter(username__in=list(ballots)):
        group_poll.designate_ballot(user, season.year, ballots[user.username])
    group_poll.publish_release(season.year, week.season_type, week.week)


def seed_rankings(season: DemoSeason, users: dict[str, User]) -> RankingSet:
    """Create the demo rankings and return the ones other seeds need."""
    out = RankingSet()
    week = _latest_week(season)
    ava, ben, cleo, dan = users[AVA], users[BEN], users[CLEO], users[DAN]
    public, link = Visibility.INSTANCE_PUBLIC, Visibility.LINK_ONLY

    out.model_recipe = _formula(
        ava,
        season,
        MODEL_RECIPE_TITLE,
        _game_stat_weights(season),
        public,
        cohort=Cohort.FBS_FCS,
    )
    made: list[RankingConfig | None] = [
        out.model_recipe,
        _template(ava, season, "balanced_efficiency", "Balanced efficiency", public),
        _template(ben, season, "offense_first", "Offense first", link),
        _template(cleo, season, "defense_first", "Defense first", public),
        _formula(
            ben,
            season,
            "Recent form",
            {"team.rushing_yards": "2", "team.total_yards": "1"},
            public,
            cohort=Cohort.FBS_FCS,
            recency_half_life_weeks=3,
        ),
    ]
    manual_ben = _manual(ben, season, "Ben's ballot", week, 0, public)
    manual_cleo = _manual(cleo, season, "Cleo's ballot", week, 2, link)
    made += [manual_ben, manual_cleo]
    if manual_ben is not None:
        out.ballots[BEN] = manual_ben
    if manual_cleo is not None:
        out.ballots[CLEO] = manual_cleo
    dan_ballot = _manual(dan, season, "Dan's top ten", week, 1, public)
    made.append(dan_ballot)
    if dan_ballot is not None:
        out.ballots[DAN] = dan_ballot

    win_rule = points_scheme.RuleRow(
        kind=RuleKind.WIN, raw_points="3", points=Decimal(3)
    )
    out.points_recipe = _points(
        ava,
        season,
        POINTS_MODEL_TITLE,
        [
            win_rule,
            points_scheme.RuleRow(
                kind=RuleKind.MARGIN_BAND,
                raw_min="14",
                margin_min=14.0,
                raw_points="1",
                points=Decimal(1),
            ),
        ],
        public,
    )
    rushing = _stat("team.rushing_yards")
    rule_rows = [
        points_scheme.RuleRow(kind=RuleKind.WIN, raw_points="2", points=Decimal(2)),
        points_scheme.RuleRow(kind=RuleKind.LOSS, raw_points="1", points=Decimal(1)),
    ]
    if rushing is not None:
        rule_rows.append(
            points_scheme.RuleRow(
                kind=RuleKind.STAT_VS_OPPONENT,
                stat=rushing,
                comparison=Comparison.MORE,
                raw_points="1",
                points=Decimal(1),
            )
        )
    made += [out.points_recipe, _points(cleo, season, "Wins and grit", rule_rows, link)]

    made += [
        _staged(
            ben,
            season,
            "Offense then defense",
            [
                _stats_stage(
                    "Offense", {"team.off_ppa": "1", "team.off_success_rate": "1"}
                ),
                _stats_stage(
                    "Defense", {"team.def_ppa": "1", "team.def_success_rate": "1"}
                ),
                _combine_stage("Overall", {0: "1", 1: "1"}),
            ],
            public,
        ),
        _staged(
            dan,
            season,
            "Net efficiency",
            [
                _stats_stage(
                    "Net", {"team.net_ppa": "2", "team.net_success_rate": "1"}
                ),
                _stats_stage("Record", {"team.win_pct": "1"}),
                _combine_stage("Blend", {0: "3", 1: "1"}),
            ],
            link,
        ),
    ]

    polls = [
        consensus.SourceRow(kind=SourceKind.POLL, poll_type=PollType.AP, weight="1"),
        consensus.SourceRow(
            kind=SourceKind.POLL, poll_type=PollType.COACHES, weight="1"
        ),
    ]
    made.append(
        _consensus(
            ben,
            season,
            "AP and Coaches consensus",
            week,
            polls,
            CombineMethod.AVERAGE_RANK,
            public,
        )
    )
    mixed = [
        consensus.SourceRow(kind=SourceKind.POLL, poll_type=PollType.AP, weight="2"),
    ]
    if manual_ben is not None:
        mixed.append(
            consensus.SourceRow(kind=SourceKind.RANKING, ranking=manual_ben, weight="1")
        )
    made.append(
        _consensus(
            cleo,
            season,
            "AP plus Ben's ballot",
            week,
            mixed,
            CombineMethod.BORDA,
            link,
        )
    )
    base = made[-2]
    made.append(_adjusted(ben, base, week))
    made.append(_fork(dan, out.model_recipe, "Ground game and defense (Dan's take)"))
    _group_poll(season, week, out.ballots)

    out.all = [config for config in made if config is not None]
    return out
