"""The signed-in part of the home page: what a member pinned and their own models.

Every query is bounded by a fixed limit (pins by ``MAX_PER_KIND``, games and
models by the constants below), so the cost does not grow with the data. Only
stored rows are read: upcoming picks are the ones already locked, never a fresh
forecast, and nothing here calls CFBD.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.base_user import AbstractBaseUser
from django.db.models import Case, IntegerField, Q, Value, When
from django.urls import reverse
from django.utils import timezone

from accounts.services.member_names import member_name
from core.services.favorites import FavoriteIds, favorite_ids
from predictions.models import (
    ModelWeekSummary,
    Pick,
    PickStatus,
    PredictiveModel,
)
from rankings.models import Visibility
from stats.models import Conference, Game, Team
from stats.services.team_codes import team_paths

logger = logging.getLogger(__name__)

UPCOMING_GAMES = 8
OWN_MODELS = 5
GROUP_UPDATES = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class PinLink:
    """One pinned item and where it lives."""

    label: str
    url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PickCall:
    """One model's locked call on a game."""

    model_name: str
    model_url: str
    pick: str
    margin: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class UpcomingGame:
    """A game for a pinned team or conference, with the visible models' picks."""

    kickoff: datetime | None
    matchup: str
    url: str
    week: int
    picks: tuple[PickCall, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelWeek:
    """One of the member's own models and its latest graded week."""

    name: str
    url: str
    season: int | None
    week: int | None
    graded: int
    correct: int


@dataclass(frozen=True, slots=True, kw_only=True)
class GroupUpdate:
    """A recently created model that another member shared with the instance."""

    name: str
    url: str
    owner_name: str
    created_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class FavoritesHome:
    """Everything the member's dashboard renders."""

    teams: tuple[PinLink, ...]
    conferences: tuple[PinLink, ...]
    models: tuple[PinLink, ...]
    games: tuple[UpcomingGame, ...]
    own_models: tuple[ModelWeek, ...]
    group_updates: tuple[GroupUpdate, ...]

    @property
    def has_pins(self) -> bool:
        """Return whether the member has pinned anything."""
        return bool(self.teams or self.conferences or self.models)


def _model_url(model: PredictiveModel) -> str:
    """Return the page of ``model``."""
    return reverse("predictions:model", kwargs={"slug": model.slug})


def _upcoming_games(ids: FavoriteIds, now: datetime) -> list[Game]:
    """Return the next games of the pinned teams and conferences, soonest first."""
    if not ids.teams and not ids.conferences:
        return []
    side = Q(home_team_season__team_id__in=ids.teams) | Q(
        away_team_season__team_id__in=ids.teams
    )
    if ids.conferences:
        side |= Q(home_team_season__conference_id__in=ids.conferences) | Q(
            away_team_season__conference_id__in=ids.conferences
        )
    return list(
        Game.objects.filter(side, start_date__gte=now, completed=False, cancelled=False)
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "pk")[:UPCOMING_GAMES]
    )


def _picks_by_game(games: list[Game], model_ids: set[int]) -> dict[int, list[PickCall]]:
    """Return the locked calls of ``model_ids`` on ``games``, grouped by game."""
    if not games or not model_ids:
        return {}
    picks = (
        Pick.objects.filter(
            game__in=[g.pk for g in games],
            model_id__in=model_ids,
            status=PickStatus.PICK,
            voided_at__isnull=True,
        )
        .select_related(
            "model", "game__home_team_season__team", "game__away_team_season__team"
        )
        .order_by("game_id", "model__name", "model_id")
    )
    grouped: dict[int, list[PickCall]] = {}
    for pick in picks:
        side = (
            pick.game.home_team_season
            if pick.pick_home is True
            else pick.game.away_team_season
        )
        grouped.setdefault(pick.game_id, []).append(
            PickCall(
                model_name=pick.model.name,
                model_url=_model_url(pick.model),
                pick=side.team.school,
                margin=pick.margin,
            )
        )
    return grouped


def _own_models(user: AbstractBaseUser) -> list[PredictiveModel]:
    """Return the member's newest live models."""
    return list(
        PredictiveModel.objects.filter(owner=user, retired_at__isnull=True)[:OWN_MODELS]
    )


def _latest_weeks(models: list[PredictiveModel]) -> dict[int, ModelWeekSummary]:
    """Return each model's most recent graded week, in one query."""
    if not models:
        return {}
    rows = (
        ModelWeekSummary.objects.filter(model__in=models, graded__gt=0)
        .annotate(
            phase=Case(
                When(season_type="postseason", then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            )
        )
        .order_by("model_id", "-season_id", "-phase", "-week")
        .distinct("model_id")
    )
    return {row.model_id: row for row in rows}


def _group_updates(user: AbstractBaseUser) -> list[PredictiveModel]:
    """Return the newest models other members shared with the whole instance."""
    return list(
        PredictiveModel.objects.filter(visibility=Visibility.INSTANCE_PUBLIC)
        .exclude(owner=user)
        .select_related("owner")
        .order_by("-created_at", "-pk")[:GROUP_UPDATES]
    )


def build_favorites_home(user: AbstractBaseUser) -> FavoritesHome:
    """Gather the member's dashboard; the queries are bounded by constants."""
    ids = favorite_ids(user)
    now = timezone.now()
    teams = Team.objects.filter(pk__in=ids.teams).order_by("school")
    conferences = Conference.objects.filter(pk__in=ids.conferences).order_by("name")
    pinned_models = list(
        PredictiveModel.objects.filter(pk__in=ids.models).order_by("name", "pk")
    )
    own = _own_models(user)
    games = _upcoming_games(ids, now)
    picks = _picks_by_game(games, set(ids.models) | {m.pk for m in own})
    weeks = _latest_weeks(own)
    own_rows = []
    for model in own:
        week = weeks.get(model.pk)
        own_rows.append(
            ModelWeek(
                name=model.name,
                url=_model_url(model),
                season=week.season_id if week else None,
                week=week.week if week else None,
                graded=week.graded if week else 0,
                correct=week.su_correct if week else 0,
            )
        )
    paths = team_paths(teams)
    return FavoritesHome(
        teams=tuple(PinLink(label=t.school, url=paths[t.pk]) for t in teams),
        conferences=tuple(
            PinLink(label=c.name, url=reverse("stats:conferences")) for c in conferences
        ),
        models=tuple(PinLink(label=m.name, url=_model_url(m)) for m in pinned_models),
        games=tuple(
            UpcomingGame(
                kickoff=g.start_date,
                url=reverse("stats:game-page", args=[g.pk]),
                matchup=(
                    f"{g.away_team_season.team.school} at "
                    f"{g.home_team_season.team.school}"
                ),
                week=g.week,
                picks=tuple(picks.get(g.pk, ())),
            )
            for g in games
        ),
        own_models=tuple(own_rows),
        group_updates=tuple(
            GroupUpdate(
                name=m.name,
                url=_model_url(m),
                owner_name=member_name(m.owner),
                created_at=m.created_at,
            )
            for m in _group_updates(user)
        ),
    )
