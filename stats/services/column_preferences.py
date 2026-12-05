"""Save and read a member's default leaderboard columns (E6-09).

Only a signed-in member can save, and only for themselves: every function takes
the user and touches that user's rows alone. A ``cols`` in the URL always wins
over a saved default (see ``column_picker``).
"""

import logging
import re
from collections.abc import Mapping
from urllib.parse import urlencode

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from accounts.models import User
from stats.models import LeaderboardBoard, LeaderboardColumnPreference
from stats.services.column_picker import (
    MAX_COLUMNS,
    RowColumns,
    SavePanel,
    parse_columns,
)
from stats.services.leaderboard_tabs import PLAYER_TABS, TABS

logger = logging.getLogger(__name__)

type Viewer = AbstractBaseUser | AnonymousUser | None


class InvalidColumnPreferenceError(ValueError):
    """Raised when a board, category or column list cannot be saved."""


def _member(viewer: Viewer) -> User | None:
    """Return ``viewer`` when it is a signed-in member, else None.

    ``AnonymousUser`` and None are not ``User`` instances.
    """
    return viewer if isinstance(viewer, User) else None


def _tab_keys(board: str, category: str) -> tuple[str, ...]:
    """Return the stat keys of ``category`` on ``board``, or raise if unknown."""
    if board not in LeaderboardBoard.values:
        raise InvalidColumnPreferenceError(f"Unknown board: {board}.")
    tabs = TABS if board == LeaderboardBoard.TEAM else PLAYER_TABS
    for tab in tabs:
        if tab.slug == category:
            return tab.stat_keys
    raise InvalidColumnPreferenceError(f"Unknown category: {category}.")


def saved_columns(viewer: Viewer, board: str, category: str) -> str | None:
    """Return the viewer's saved columns as a ``cols`` string, or None."""
    member = _member(viewer)
    if member is None:
        return None
    preference = LeaderboardColumnPreference.objects.filter(
        user=member, board=board, category=category
    ).first()
    if preference is None:
        return None
    return ",".join(str(key) for key in preference.columns)


def save_columns(viewer: Viewer, board: str, category: str, raw: str) -> list[str]:
    """Save ``raw`` (a ``cols`` string) as the viewer's default and return the keys.

    Raises:
        PermissionDenied: The viewer is not signed in.
        InvalidColumnPreferenceError: Unknown board or category, or no valid stat.
    """
    member = _member(viewer)
    if member is None:
        raise PermissionDenied("Sign in to save your columns.")
    allowed = set(_tab_keys(board, category))
    keys = [k for k in parse_columns(raw) if k in allowed][:MAX_COLUMNS]
    if not keys:
        raise InvalidColumnPreferenceError("Choose at least one valid stat to save.")
    LeaderboardColumnPreference.objects.update_or_create(
        user=member, board=board, category=category, defaults={"columns": keys}
    )
    logger.info("Saved %s/%s columns for user %s", board, category, member.pk)
    return keys


def clear_columns(viewer: Viewer, board: str, category: str) -> None:
    """Delete the viewer's saved default for ``category``; a no-op if none.

    Raises:
        PermissionDenied: The viewer is not signed in.
    """
    member = _member(viewer)
    if member is None:
        raise PermissionDenied("Sign in to change your columns.")
    LeaderboardColumnPreference.objects.filter(
        user=member, board=board, category=category
    ).delete()


def save_panel(
    viewer: Viewer,
    board: str,
    category: str,
    columns: RowColumns,
    params: Mapping[str, str],
    has_saved: bool,
) -> SavePanel | None:
    """Return the save controls for a signed-in viewer, else None."""
    if _member(viewer) is None:
        return None
    filters = tuple((k, params[k]) for k in RETURN_KEYS if params.get(k, "") != "")
    return SavePanel(
        board=board,
        category=category,
        cols=",".join(columns.shown),
        filters=filters,
        has_saved=has_saved,
        using_saved=columns.using_saved,
    )


# Board settings that survive a save, in the order they go back in the address.
RETURN_KEYS = (
    "category",
    "season",
    "position",
    "conference",
    "division",
    "stat",
    "dir",
    "minimum",
    "show_all",
)
_NUMBER = re.compile(r"\d{1,9}")
_WORD = re.compile(r"[A-Za-z0-9_.-]{1,60}")
_CHOICES = {"dir": {"asc", "desc"}, "division": {"fbs", "fcs", "all"}}


def return_query(posted: Mapping[str, str]) -> str:
    """Rebuild the board's query string from the posted settings.

    Each value is checked on its own (a number, a short word, or one of a fixed
    set) and anything else is dropped, so the address a save returns to is built
    here rather than copied from the request.
    """
    pairs: list[tuple[str, str]] = []
    for key in RETURN_KEYS:
        value = posted.get(key, "")
        if key in _CHOICES:
            if value in _CHOICES[key]:
                pairs.append((key, value))
        elif key == "show_all":
            if value == "on":
                pairs.append((key, "on"))
        elif key in {"season", "conference", "minimum"}:
            if match := _NUMBER.fullmatch(value):
                pairs.append((key, str(int(match.group()))))
        elif match := _WORD.fullmatch(value):
            pairs.append((key, match.group()))
    return urlencode(pairs)
