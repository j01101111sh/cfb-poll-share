"""Pinning teams, conferences and models, and reading a member's pins.

Pins are private: every function takes the member and only touches their rows.
The per-kind cap keeps the home page's queries bounded however many a member pins.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from core.models import Favorite
from predictions.models import PredictiveModel
from predictions.services.access import can_view_model
from stats.models import Conference, Team

logger = logging.getLogger(__name__)

MAX_PER_KIND = 25


class FavoriteKind(StrEnum):
    """What a pin points at."""

    TEAM = "team"
    CONFERENCE = "conference"
    MODEL = "model"


class FavoriteError(Exception):
    """A pin could not be changed; the message is safe to show the member."""


@dataclass(frozen=True, slots=True, kw_only=True)
class FavoriteIds:
    """A member's pinned primary keys, oldest pin first."""

    teams: tuple[int, ...]
    conferences: tuple[int, ...]
    models: tuple[int, ...]


def _field(kind: FavoriteKind) -> str:
    """Return the ``Favorite`` field name for ``kind``."""
    return kind.value


def _target_exists(user: AbstractBaseUser, kind: FavoriteKind, pk: int) -> bool:
    """Return whether ``pk`` is a real target of ``kind`` that ``user`` may pin."""
    match kind:
        case FavoriteKind.TEAM:
            return Team.objects.filter(pk=pk).exists()
        case FavoriteKind.CONFERENCE:
            return Conference.objects.filter(pk=pk).exists()
        case FavoriteKind.MODEL:
            model = PredictiveModel.objects.filter(pk=pk).first()
            if model is not None and not can_view_model(user, model):
                raise PermissionDenied
            return model is not None


def favorite_ids(user: AbstractBaseUser) -> FavoriteIds:
    """Return all of ``user``'s pins in one query."""
    teams: list[int] = []
    conferences: list[int] = []
    models: list[int] = []
    for team_id, conference_id, model_id in Favorite.objects.filter(
        user=user
    ).values_list("team_id", "conference_id", "model_id"):
        if team_id is not None:
            teams.append(team_id)
        elif conference_id is not None:
            conferences.append(conference_id)
        elif model_id is not None:
            models.append(model_id)
    return FavoriteIds(
        teams=tuple(teams), conferences=tuple(conferences), models=tuple(models)
    )


def is_favorite(
    user: AbstractBaseUser | AnonymousUser | None, kind: FavoriteKind, pk: int
) -> bool:
    """Return whether ``user`` has pinned ``pk``; False for anonymous visitors."""
    if user is None or not user.is_authenticated:
        return False
    return Favorite.objects.filter(user=user, **{f"{_field(kind)}_id": pk}).exists()


def set_favorite(
    user: AbstractBaseUser, kind: FavoriteKind, pk: int, *, pinned: bool
) -> bool:
    """Pin or unpin ``pk`` for ``user`` and return the resulting state.

    Both directions are idempotent. Raises ``FavoriteError`` for an unknown
    target or when the member is at the cap, and ``PermissionDenied`` for a
    model they may not open.
    """
    key = f"{_field(kind)}_id"
    if not pinned:
        Favorite.objects.filter(user=user, **{key: pk}).delete()
        return False
    if not _target_exists(user, kind, pk):
        raise FavoriteError("That item no longer exists.")
    if Favorite.objects.filter(user=user, **{key: pk}).exists():
        return True
    count = Favorite.objects.filter(user=user, **{f"{_field(kind)}__isnull": False})
    if count.count() >= MAX_PER_KIND:
        raise FavoriteError(
            f"You can pin at most {MAX_PER_KIND} {kind.value}s. Unpin one first."
        )
    lookup: dict[str, Any] = {"user": user, key: pk}
    Favorite.objects.get_or_create(**lookup)
    logger.info("Member %s pinned %s %s", user.pk, kind.value, pk)
    return True
