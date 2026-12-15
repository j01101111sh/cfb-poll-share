"""Named leaderboard presets a member can open from the account menu (#498).

Only a signed-in member can save, and every function touches that member's rows
alone. Reading is forgiving: a stat key or tab that no longer exists is dropped
rather than raised, as with the default column preference.
"""

import logging
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from accounts.models import User
from core.services import features
from stats.models import LeaderboardBoard, SavedLeaderboardView
from stats.services.column_picker import MAX_COLUMNS, PARAM, parse_columns
from stats.services.column_preferences import (
    InvalidColumnPreferenceError,
    Viewer,
    return_query,
    tab_keys,
)

logger = logging.getLogger(__name__)

MAX_VIEWS = 50
NAME_MAX = 60
MENU_LIMIT = 10

_BOARD_URLS = {
    LeaderboardBoard.TEAM: "stats:leaderboards",
    LeaderboardBoard.PLAYER: "stats:player-leaderboards",
}


class InvalidSavedViewError(ValueError):
    """Raised when a view cannot be saved or renamed (bad name, board or limit)."""


class SavedViewNotFoundError(LookupError):
    """Raised when the view does not exist or belongs to someone else."""


@dataclass(frozen=True, slots=True)
class SavedViewLink:
    """A saved view ready to show: its name and where it opens."""

    pk: int
    name: str
    board_label: str
    url: str


def _member(viewer: Viewer) -> User:
    """Return ``viewer`` as a member or raise ``PermissionDenied``."""
    if isinstance(viewer, User):
        return viewer
    raise PermissionDenied("Sign in to use saved views.")


def _clean_name(name: str) -> str:
    """Return ``name`` trimmed, or raise when empty or too long."""
    cleaned = " ".join(name.split())
    if not cleaned:
        raise InvalidSavedViewError("Give the view a name.")
    if len(cleaned) > NAME_MAX:
        raise InvalidSavedViewError(f"Names are at most {NAME_MAX} characters.")
    return cleaned


def create_view(
    viewer: Viewer,
    name: str,
    board: str,
    category: str,
    cols: str,
    posted: dict[str, str],
) -> SavedLeaderboardView:
    """Save the board's current filters and columns under ``name``.

    ``posted`` holds the board's settings; they are re-checked one by one, so
    nothing arbitrary is stored.

    Raises:
        PermissionDenied: The viewer is not signed in.
        InvalidSavedViewError: Bad name, unknown board or tab, a name already in
            use, or the member already has ``MAX_VIEWS`` views.
    """
    member = _member(viewer)
    cleaned = _clean_name(name)
    try:
        allowed = set(tab_keys(board, category))
    except InvalidColumnPreferenceError as error:
        raise InvalidSavedViewError(str(error)) from error
    columns = [k for k in parse_columns(cols) if k in allowed][:MAX_COLUMNS]
    filters = {
        key: value
        for key, value in parse_qsl(return_query(posted))
        if key != "category"
    }
    existing = SavedLeaderboardView.objects.filter(user=member)
    if existing.filter(name__iexact=cleaned).exists():
        raise InvalidSavedViewError(f"You already have a view named “{cleaned}”.")
    if existing.count() >= MAX_VIEWS:
        raise InvalidSavedViewError(f"You can keep at most {MAX_VIEWS} saved views.")
    view = SavedLeaderboardView.objects.create(
        user=member,
        name=cleaned,
        board=board,
        category=category,
        filters=filters,
        columns=columns,
    )
    logger.info("Saved leaderboard view %s for user %s", view.pk, member.pk)
    return view


def _owned(viewer: Viewer, pk: int) -> SavedLeaderboardView:
    """Return the viewer's own view ``pk`` or raise ``SavedViewNotFoundError``."""
    member = _member(viewer)
    try:
        return SavedLeaderboardView.objects.get(pk=pk, user=member)
    except SavedLeaderboardView.DoesNotExist:
        raise SavedViewNotFoundError(pk) from None


def rename_view(viewer: Viewer, pk: int, name: str) -> SavedLeaderboardView:
    """Rename the viewer's view ``pk``.

    Raises:
        PermissionDenied: The viewer is not signed in.
        SavedViewNotFoundError: Not the viewer's view.
        InvalidSavedViewError: Empty, too long, or already used.
    """
    view = _owned(viewer, pk)
    cleaned = _clean_name(name)
    clash = (
        SavedLeaderboardView.objects.filter(user=view.user, name__iexact=cleaned)
        .exclude(pk=view.pk)
        .exists()
    )
    if clash:
        raise InvalidSavedViewError(f"You already have a view named “{cleaned}”.")
    view.name = cleaned
    view.save(update_fields=["name", "updated_at"])
    return view


def delete_view(viewer: Viewer, pk: int) -> None:
    """Delete the viewer's view ``pk``.

    Raises:
        PermissionDenied: The viewer is not signed in.
        SavedViewNotFoundError: Not the viewer's view.
    """
    _owned(viewer, pk).delete()


def view_url(view: SavedLeaderboardView) -> str:
    """Return the board address that reopens ``view``.

    The query is rebuilt from the stored settings each time. A tab that is gone
    falls back to the board's first tab, and stale stat keys are dropped.
    """
    base = reverse(_BOARD_URLS.get(LeaderboardBoard(view.board), "stats:leaderboards"))
    params = {str(k): str(v) for k, v in dict(view.filters).items()}
    params["category"] = view.category
    pairs = parse_qsl(return_query(params))
    try:
        allowed = set(tab_keys(view.board, view.category))
    except InvalidColumnPreferenceError:
        pairs = [(k, v) for k, v in pairs if k != "category"]
        allowed = set()
    keys = [str(k) for k in view.columns if k in allowed][:MAX_COLUMNS]
    if keys:
        pairs.append((PARAM, ",".join(keys)))
    return f"{base}?{urlencode(pairs)}" if pairs else base


def saved_views(viewer: Viewer, limit: int | None = None) -> list[SavedViewLink]:
    """Return the viewer's views by name, or an empty list for a visitor."""
    if isinstance(viewer, AnonymousUser) or not isinstance(viewer, User):
        return []
    rows = SavedLeaderboardView.objects.filter(user=viewer)
    if not features.is_enabled("player_stats"):
        # Saved player views stay stored but are not offered while the board is off.
        rows = rows.exclude(board=LeaderboardBoard.PLAYER)
    if limit is not None:
        rows = rows[:limit]
    labels = dict(LeaderboardBoard.choices)
    return [
        SavedViewLink(
            pk=row.pk,
            name=row.name,
            board_label=str(labels.get(row.board, row.board)),
            url=view_url(row),
        )
        for row in rows
    ]
