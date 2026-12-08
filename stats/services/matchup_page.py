"""Everything the head-to-head matchup page shows for two teams (E11-04).

Two teams in one season, stat by stat. The bars are the same polarity-adjusted
FBS percentiles as the team profile (``profile_percentile``), so a longer bar is
always better and the stronger side of each stat is the one with the higher
percentile. Nothing here calls CFBD or stores a derived value.

The optional projection comes from a predictive model the viewer may open. It
is an unlocked preview (``predictions.services.matchup_projection``): it is not
a pick, writes nothing and never locks the model. Anonymous visitors see the
comparison but not the projection, because models are for signed-in members.

Query cost: the team and season lists are 3 queries; each bar costs 4 per team.
"""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

from django.db.models import Max

from predictions.models import PredictiveModel
from predictions.services.access import can_view_model
from predictions.services.matchup_projection import (
    MatchupProjection,
    Site,
    project_matchup,
)
from rankings.services.access import Actor
from stats.models import StatDefinition, StatEntity, Team, TeamSeason
from stats.services.profile_games import InvalidProfileQueryError
from stats.services.profile_percentile import Cohort, stat_percentile
from stats.services.stat_format import format_stat_value
from stats.services.team_profile_page import PERCENTILE_STAT_KEYS

logger = logging.getLogger(__name__)

# Labels for the site toggle, in display order.
SITE_LABELS: tuple[tuple[Site, str], ...] = (
    (Site.NEUTRAL, "Neutral site"),
    (Site.A_HOME, "Team A at home"),
    (Site.B_HOME, "Team B at home"),
)

Side = Literal["a", "b"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SideValue:
    """One team's value and standing for one stat (best percentile is 100)."""

    value: str
    percentile: float
    rank: int
    cohort_size: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MatchupBar:
    """One stat for both teams. ``stronger`` is None on a tie or a missing side."""

    key: str
    label: str
    a: SideValue | None
    b: SideValue | None
    stronger: Side | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamOption:
    """One team in a picker."""

    pk: int
    school: str
    selected: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelOption:
    """One predictive model in the picker."""

    slug: str
    name: str
    selected: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteOption:
    """One choice of the site toggle."""

    value: str
    label: str
    selected: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Projection:
    """A model's forecast and the words to show with it."""

    model: PredictiveModel
    result: MatchupProjection
    headline: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Matchup:
    """The page's content.

    ``bars`` is empty until two different teams with stored seasons are chosen;
    ``problem`` then says what is missing. ``season`` is None for an empty
    warehouse.
    """

    team_a: Team | None
    team_b: Team | None
    season: int | None
    seasons: tuple[int, ...]
    teams: tuple[TeamOption, ...]
    teams_b: tuple[TeamOption, ...]
    bars: tuple[MatchupBar, ...]
    problem: str | None
    sites: tuple[SiteOption, ...]
    models: tuple[ModelOption, ...]
    projection: Projection | None
    projection_needs_sign_in: bool
    projection_problem: str | None


def _definitions() -> dict[str, StatDefinition]:
    """Return the defined bar stats in display order; undefined ones are left out."""
    found = {
        d.key: d for d in StatDefinition.objects.filter(key__in=PERCENTILE_STAT_KEYS)
    }
    return {key: found[key] for key in PERCENTILE_STAT_KEYS if key in found}


def _parse_int(value: str | None) -> int | None:
    """Return ``value`` as an int, or None when it is not one."""
    try:
        return int(value) if value is not None and value != "" else None
    except ValueError:
        return None


def _side(
    definition: StatDefinition, team_season: TeamSeason | None
) -> SideValue | None:
    """Return a team's standing for one stat, or None if it has no value."""
    if team_season is None:
        return None
    try:
        standing = stat_percentile(
            StatEntity.TEAM, team_season.pk, definition.key, Cohort.FBS
        )
    except InvalidProfileQueryError:
        logger.warning("Matchup bar skipped for %s", definition.key, exc_info=True)
        return None
    if standing is None:
        return None
    return SideValue(
        value=format_stat_value(definition, standing.value),
        percentile=standing.percentile,
        rank=standing.rank,
        cohort_size=standing.cohort_size,
    )


def _stronger(a: SideValue | None, b: SideValue | None) -> Side | None:
    """Return the side with the higher percentile (polarity is already applied)."""
    if a is None or b is None or a.percentile == b.percentile:
        return None
    return "a" if a.percentile > b.percentile else "b"


def _bars(a: TeamSeason | None, b: TeamSeason | None) -> tuple[MatchupBar, ...]:
    """Return a side-by-side bar for each stat either team has a value for."""
    bars: list[MatchupBar] = []
    for key, definition in _definitions().items():
        side_a, side_b = _side(definition, a), _side(definition, b)
        if side_a is None and side_b is None:
            continue
        bars.append(
            MatchupBar(
                key=key,
                label=definition.short_label or key,
                a=side_a,
                b=side_b,
                stronger=_stronger(side_a, side_b),
            )
        )
    return tuple(bars)


def _default_season(team_ids: Sequence[int]) -> int | None:
    """Return the latest season every chosen team has, else the latest any has."""
    years = [
        set(
            TeamSeason.objects.filter(team_id=team_id).values_list(
                "season_id", flat=True
            )
        )
        for team_id in team_ids
    ]
    shared = years[0].intersection(*years[1:]) if years else set[int]()
    if shared:
        return max(shared)
    seasons = TeamSeason.objects.all()
    if team_ids:
        seasons = seasons.filter(team_id__in=team_ids)
    return cast("int | None", seasons.aggregate(top=Max("season_id"))["top"])


def _headline(result: MatchupProjection, team_a: Team, team_b: Team) -> str | None:
    """Return "Alpha by 3.5 (62% to win)", or None when there is no forecast."""
    if result.margin_a is None or result.win_probability_a is None:
        return None
    if result.toss_up:
        return "A toss-up (50% each)"
    leader, margin, chance = (
        (team_a, result.margin_a, result.win_probability_a)
        if result.margin_a > 0
        else (team_b, -result.margin_a, 1 - result.win_probability_a)
    )
    return f"{leader.school} by {margin:.1f} ({chance:.0%} to win)"


def _projection(
    user: Actor,
    slug: str,
    season: int,
    team_a: Team,
    team_b: Team,
    site: Site,
    now: datetime | None,
) -> tuple[Projection | None, str | None]:
    """Return the projection for model ``slug`` and a problem message if none."""
    model = PredictiveModel.objects.filter(slug=slug).first()
    if model is None or not can_view_model(user, model):
        return None, "That model was not found."
    result = project_matchup(model, season, team_a.pk, team_b.pk, site, now=now)
    problem = None
    if result.unscored:
        names = " and ".join(
            team.school
            for side, team in (("a", team_a), ("b", team_b))
            if side in result.unscored
        )
        problem = f"The model cannot score {names} before kickoff yet, so there is no forecast."
    return Projection(
        model=model, result=result, headline=_headline(result, team_a, team_b)
    ), problem


def _model_options(
    own: Iterable[PredictiveModel], projection: Projection | None, slug: str
) -> tuple[ModelOption, ...]:
    """List the viewer's models, plus a model opened by link that is not theirs."""
    options = [
        ModelOption(slug=m.slug, name=m.name, selected=m.slug == slug) for m in own
    ]
    if projection is not None and all(o.slug != slug for o in options):
        options.append(
            ModelOption(slug=slug, name=projection.model.name, selected=True)
        )
    return tuple(options)


def build_matchup(
    params: Mapping[str, str], user: Actor, *, now: datetime | None = None
) -> Matchup:
    """Build the comparison from the query string ``params`` for ``user``.

    ``team`` and ``vs`` are the two ``Team`` primary keys, ``season`` the year
    (the latest both teams share by default), ``model`` a predictive model slug
    and ``site`` one of ``neutral``, ``a-home`` and ``b-home``. Anything
    unknown is ignored, so a stale shared link still opens.
    """
    teams = {t.pk: t for t in Team.objects.order_by("school")}
    team_a = teams.get(_parse_int(params.get("team")) or 0)
    team_b = teams.get(_parse_int(params.get("vs")) or 0)
    chosen = [t.pk for t in (team_a, team_b) if t is not None]
    seasons = tuple(
        TeamSeason.objects.order_by("-season_id")
        .values_list("season_id", flat=True)
        .distinct()
    )
    year = _parse_int(params.get("season"))
    if year not in seasons:
        year = _default_season(chosen)
    team_seasons = {
        ts.team_id: ts
        for ts in TeamSeason.objects.filter(season_id=year, team_id__in=chosen)
    }
    ts_a = team_seasons.get(team_a.pk) if team_a else None
    ts_b = team_seasons.get(team_b.pk) if team_b else None

    problem: str | None = None
    if team_a is None or team_b is None:
        problem = "Pick two teams to compare."
    elif team_a.pk == team_b.pk:
        problem = "Pick two different teams."
    else:
        missing = [t.school for t, ts in ((team_a, ts_a), (team_b, ts_b)) if ts is None]
        if missing:
            problem = f"{' and '.join(missing)} has no stats for {year}."
    comparable = problem is None
    bars = _bars(ts_a, ts_b) if comparable else ()
    if comparable and not bars:
        problem = "No stats to compare for this season yet."

    site_param = params.get("site", "")
    site = next((s for s, _ in SITE_LABELS if s.value == site_param), Site.NEUTRAL)
    member = user if user is not None and user.is_authenticated else None
    slug = params.get("model", "")
    own = (
        PredictiveModel.objects.filter(
            owner_id=member.pk, retired_at__isnull=True
        ).order_by("name")
        if member is not None
        else PredictiveModel.objects.none()
    )
    projection: Projection | None = None
    projection_problem: str | None = None
    if (
        slug
        and member is not None
        and comparable
        and year is not None
        and team_a
        and team_b
    ):
        projection, projection_problem = _projection(
            member, slug, year, team_a, team_b, site, now
        )
    return Matchup(
        team_a=team_a,
        team_b=team_b,
        season=year,
        seasons=seasons,
        teams=tuple(
            TeamOption(
                pk=t.pk,
                school=t.school,
                selected=team_a is not None and t.pk == team_a.pk,
            )
            for t in teams.values()
        ),
        teams_b=tuple(
            TeamOption(
                pk=t.pk,
                school=t.school,
                selected=team_b is not None and t.pk == team_b.pk,
            )
            for t in teams.values()
        ),
        bars=bars,
        problem=problem,
        sites=tuple(
            SiteOption(value=s.value, label=label, selected=s == site)
            for s, label in SITE_LABELS
        ),
        models=_model_options(own, projection, slug),
        projection=projection,
        projection_needs_sign_in=bool(slug) and member is None,
        projection_problem=projection_problem,
    )
