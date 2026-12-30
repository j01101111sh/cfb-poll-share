"""Consensus rankings: merge polls, member rankings and computer ratings.

A consensus ranking is a hand-ordered ranking (``mode`` ``manual``, so the results
page, permalinks, poll comparison, gallery, exports and forks work unchanged)
whose order is computed from its sources by ``rankings.services.combine``. The
recipe (``combine_method``, ``unranked_rule`` and ``ConsensusSource`` rows) says
how, and is kept so the owner can recompute it.

It is a snapshot, not a live view: the order is stored when the owner saves or
presses recompute, and later changes to a source do not move it. That keeps a
shared link stable, lets a source be edited or deleted without surprises, and
means nothing that happened after the snapshot can reach it. Like every
hand-ordered ranking it cannot be made predictive.

Sources follow access rules: a member may combine only rankings they may open
(``require_view``), and a result that uses someone else's ``link_only`` ranking
stays ``link_only``. Nothing here calls CFBD.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from rankings.models import (
    CombineMethod,
    ConsensusSource,
    ManualRankingEntry,
    Mode,
    RankingConfig,
    SourceKind,
    UnrankedRule,
    Visibility,
)
from rankings.services.access import can_view, is_owner, require_edit
from rankings.services.combine import RankedSource, combine
from rankings.services.compute import resolve_season
from rankings.services.config_hash import replacing_rows
from rankings.services.manual import MAX_TEAMS
from rankings.services.ranking_results import build_results, poll_weeks
from stats.models import Poll, PollEntry, PollType, RatingSystem, TeamSeason
from stats.services.ratings import SYSTEM_ORDER, release_at_week

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

# A consensus needs something to agree on, and a page needs to stay readable.
MIN_SOURCES = 2
MAX_SOURCES = 12
DEFAULT_WEIGHT = Decimal(1)
MAX_WEIGHT = Decimal("999.999")
MIN_WEIGHT = Decimal("0.001")


@dataclass(slots=True)
class SourceRow:
    """One source as the editor shows it: what it is, its weight and any problem.

    ``token`` is what the page posts: ``poll:ap``, ``rating:sp`` or
    ``ranking:<slug>``. ``weight`` is kept as typed so a bad value can be shown.
    """

    kind: str
    weight: str = "1"
    poll_type: str = ""
    rating_system: str = ""
    ranking: RankingConfig | None = None
    error: str = ""

    @property
    def token(self) -> str:
        """Return the posted form of this source."""
        match self.kind:
            case SourceKind.POLL:
                return f"poll:{self.poll_type}"
            case SourceKind.RATING:
                return f"rating:{self.rating_system}"
            case _:
                return f"ranking:{self.ranking.slug if self.ranking else ''}"

    @property
    def label(self) -> str:
        """Return a name for the source."""
        match self.kind:
            case SourceKind.POLL:
                return str(PollType(self.poll_type).label)
            case SourceKind.RATING:
                return str(RatingSystem(self.rating_system).label)
            case _:
                return self.ranking.title if self.ranking else "Missing ranking"

    @property
    def weight_value(self) -> Decimal | None:
        """Return the weight as a number, or None if it is not a usable one."""
        try:
            value = Decimal(self.weight.strip())
        except InvalidOperation:
            return None
        if not value.is_finite() or not MIN_WEIGHT <= value <= MAX_WEIGHT:
            return None
        return value


@dataclass(frozen=True, slots=True)
class SourceChoice:
    """A source the picker offers."""

    token: str
    label: str
    group: str


def parse_source_rows(tokens: Sequence[str], weights: Sequence[str]) -> list[SourceRow]:
    """Return the posted sources as rows, dropping unknown tokens and repeats."""
    rows: list[SourceRow] = []
    seen: set[str] = set()
    for index, raw in enumerate(tokens):
        kind, _, value = raw.partition(":")
        weight = weights[index].strip() if index < len(weights) else "1"
        row: SourceRow | None = None
        if kind == SourceKind.POLL and value in PollType.values:
            row = SourceRow(SourceKind.POLL, weight, poll_type=value)
        elif kind == SourceKind.RATING and value in RatingSystem.values:
            row = SourceRow(SourceKind.RATING, weight, rating_system=value)
        elif kind == SourceKind.RANKING:
            found = RankingConfig.objects.filter(slug=value).first()
            if found is not None:
                row = SourceRow(SourceKind.RANKING, weight, ranking=found)
        if row is not None and row.token not in seen:
            seen.add(row.token)
            rows.append(row)
    return rows


def stored_source_rows(config: RankingConfig) -> list[SourceRow]:
    """Return the saved sources of ``config`` as editor rows."""
    return [
        SourceRow(
            kind=s.kind,
            weight=f"{s.weight.normalize():f}",
            poll_type=s.poll_type,
            rating_system=s.rating_system,
            ranking=s.source,
        )
        for s in config.consensus_sources.select_related("source")
        if s.kind != SourceKind.RANKING or s.source is not None
    ]


def source_choices(user: User, config: RankingConfig) -> list[SourceChoice]:
    """Return every source ``user`` may add: polls, ratings and rankings they may open.

    Rankings are the listed (``instance_public``) ones plus the user's own, never
    ``config`` itself.
    """
    # Imported here: ``listed_rankings`` and ``owned_rankings`` are only needed here.
    from rankings.services.access import listed_rankings, owned_rankings

    choices = [
        SourceChoice(f"poll:{value}", str(label), "Polls")
        for value, label in PollType.choices
    ]
    choices += [
        SourceChoice(f"rating:{system}", str(RatingSystem(system).label), "Ratings")
        for system in SYSTEM_ORDER
    ]
    ranking_ids = {r.pk: r for r in listed_rankings(user).select_related("owner")}
    ranking_ids |= {r.pk: r for r in owned_rankings(user)}
    for ranking in sorted(ranking_ids.values(), key=lambda r: r.title.lower()):
        if ranking.pk != config.pk and can_view(user, ranking):
            choices.append(
                SourceChoice(f"ranking:{ranking.slug}", ranking.title, "Rankings")
            )
    return choices


def effective_visibility(user: User, rows: Sequence[SourceRow], requested: str) -> str:
    """Return the visibility the result may have.

    The result inherits the most restrictive visibility of its sources unless
    ``user`` owns them: using someone else's ``link_only`` ranking forces
    ``link_only``, because its owner shared it only with people holding the
    link. Polls and ratings are instance data and never restrict.
    """
    for row in rows:
        ranking = row.ranking
        if (
            ranking is not None
            and ranking.visibility == Visibility.LINK_ONLY
            and not is_owner(user, ranking)
        ):
            return Visibility.LINK_ONLY
    return requested


def _source_ranks(row: SourceRow, config: RankingConfig, season: int) -> RankedSource:
    """Return the ranks one source gives each team season for ``config``'s week.

    Raises:
        ValidationError: If the source has nothing for that season and week.
    """
    label = row.label
    if row.kind == SourceKind.POLL:
        entries = PollEntry.objects.filter(
            poll__in=Poll.objects.filter(
                season_id=season,
                season_type=config.week_season_type,
                week=config.week,
                poll_type=row.poll_type,
            )
        )
        ranks = {e.team_season_id: e.rank for e in entries}
        if not ranks:
            raise ValidationError(f"{label} has no release for this week.")
        return RankedSource.of(label, float(row.weight_value or 1), ranks)
    if row.kind == SourceKind.RATING:
        snapshot = release_at_week(
            season, row.rating_system, config.week_season_type, config.week or 0
        )
        if snapshot is None or not snapshot.entries:
            raise ValidationError(f"{label} has no ratings stored for this week.")
        ranks = {team: e.rank for team, e in snapshot.entries.items()}
        return RankedSource.of(label, float(row.weight_value or 1), ranks)
    ranking = row.ranking
    if ranking is None:
        raise ValidationError(f"{label} is missing.")
    if resolve_season(ranking) != season:
        raise ValidationError(f"{label} is for a different season.")
    if ranking.is_manual and ranking.week_key != config.week_key:
        raise ValidationError(f"{label} is hand-ordered for a different week.")
    results = build_results(ranking, config.week_key)
    ranks = {r.team_season_id: r.rank for r in results.rows}
    if not ranks:
        raise ValidationError(f"{label} has no ranked teams.")
    return RankedSource.of(label, float(row.weight_value or 1), ranks)


def source_errors(
    user: User, config: RankingConfig, rows: Sequence[SourceRow]
) -> list[str]:
    """Check the sources and return the problems, also setting each row's ``error``.

    Needs 2 to 12 sources, a usable weight on each, rankings the user may open and
    data for ``config``'s season and week. Checks run on the server whatever the
    browser sent.
    """
    problems: list[str] = []
    if len(rows) < MIN_SOURCES:
        problems.append(f"Pick at least {MIN_SOURCES} sources.")
    if len(rows) > MAX_SOURCES:
        problems.append(f"A consensus ranking has at most {MAX_SOURCES} sources.")
    season = resolve_season(config)
    if config.week_key not in {w.key for w in poll_weeks(season)}:
        problems.append("Choose a week that has a stored poll.")
        return problems
    for row in rows:
        row.error = ""
        if row.weight_value is None:
            row.error = f"Weight must be between {MIN_WEIGHT} and {MAX_WEIGHT}."
        elif row.ranking is not None and (
            row.ranking.pk == config.pk or not can_view(user, row.ranking)
        ):
            row.error = "You cannot combine this ranking."
        else:
            try:
                _source_ranks(row, config, season)
            except ValidationError as error:
                row.error = " ".join(error.messages)
        if row.error:
            problems.append(f"{row.label}: {row.error}")
    return problems


def describe(config: RankingConfig) -> str:
    """Return the method and unranked rule in one plain sentence for the page."""
    method = CombineMethod(config.combine_method).label
    rule = UnrankedRule(config.unranked_rule).label
    return f"{method}. A team a source does not list: {rule[0].lower()}{rule[1:]}."


def _note(config: RankingConfig, score: float, listed: int, total: int) -> str:
    """Return the per-team note: the score and how many sources listed the team."""
    match config.combine_method:
        case CombineMethod.AVERAGE_RANK:
            text = f"Average rank {score:.1f}"
        case CombineMethod.BORDA:
            text = f"{score:.1f} Borda points"
        case _:
            text = f"Score {score:.2f}"
    return f"{text}, listed by {listed} of {total} sources"


def save_consensus(
    user: User, config: RankingConfig, rows: Sequence[SourceRow]
) -> RankingConfig:
    """Save ``config`` as a consensus ranking and (re)compute its order.

    ``config`` carries the title, season, week, method, rule and requested
    visibility. A new config is owned by ``user``; an existing one may be saved
    only by its owner. The order is the top 25 of the merged sources, stored as
    hand-ordered entries, so earlier orders are replaced. Visibility is lowered
    to ``link_only`` where a source requires it.

    Raises:
        PermissionDenied: If ``user`` does not own an existing ``config``.
        ValidationError: If the sources do not pass ``source_errors``.
    """
    if not config._state.adding:
        require_edit(user, config)
    errors = source_errors(user, config, rows)
    if errors:
        raise ValidationError(list(errors))
    season = resolve_season(config)
    sources = [_source_ranks(row, config, season) for row in rows]
    team_seasons = {
        ts.pk: ts
        for ts in TeamSeason.objects.filter(
            season_id=season,
            pk__in={key for source in sources for key in source.ranks},
        ).select_related("team")
    }
    merged = combine(
        [
            RankedSource(
                s.label,
                s.weight,
                {k: v for k, v in s.ranks.items() if k in team_seasons},
                s.size,
            )
            for s in sources
        ],
        config.combine_method,
        config.unranked_rule,
        names={pk: ts.team.school for pk, ts in team_seasons.items()},
        limit=MAX_TEAMS,
    )
    with transaction.atomic():
        if config._state.adding:
            config.owner = user
        config.mode = Mode.MANUAL
        config.visibility = effective_visibility(user, rows, config.visibility)
        config.save()
        config.consensus_sources.all().delete()
        ConsensusSource.objects.bulk_create(
            ConsensusSource(
                config=config,
                kind=row.kind,
                poll_type=row.poll_type,
                rating_system=row.rating_system,
                source=row.ranking,
                source_title=row.ranking.title[:120] if row.ranking else "",
                weight=row.weight_value or DEFAULT_WEIGHT,
            )
            for row in rows
        )
        with replacing_rows():
            config.manual_entries.all().delete()
        ManualRankingEntry.objects.bulk_create(
            ManualRankingEntry(
                config=config,
                team_id=team_seasons[item.key].team_id,
                position=item.rank,
                note=_note(config, item.score, item.listed, len(rows)),
            )
            for item in merged
        )
        config.save()  # refresh config_hash now the order and sources exist
    logger.info(
        "Saved consensus ranking %s: %d sources, %d teams",
        config.pk,
        len(rows),
        len(merged),
    )
    return config


def recompute(user: User, config: RankingConfig) -> RankingConfig:
    """Merge the saved sources again, so the order reflects their current state.

    Raises:
        PermissionDenied: If ``user`` does not own ``config``.
        ValidationError: If a source can no longer be used.
    """
    require_edit(user, config)
    if not config.is_consensus:
        raise PermissionDenied
    return save_consensus(user, config, stored_source_rows(config))
