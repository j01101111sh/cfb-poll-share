"""Make, change and share a hand-made bracket (#503, ADR 0016).

A member fills in a bracket for a playoff field and may change it until the
field's first kickoff, the same moment model brackets lock. After that its picks
are never written again. Only its owner changes it. A hand-made bracket has no
model behind it, so it can never reach the predictive leaderboard.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import User
from predictions.exceptions import BracketError
from predictions.models import HumanBracket, HumanBracketPick, PlayoffField
from predictions.services.bracket_build import check_open, field_format
from predictions.services.bracket_real import field_seeds
from predictions.services.human_bracket_view import EntryLayout, entry_layout
from rankings.models import Visibility
from rankings.services.access import Actor

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EntrySaved:
    """What saving an entry did: the entry, and how many picks it holds."""

    bracket: HumanBracket
    layout: EntryLayout
    created: bool

    @property
    def made(self) -> int:
        """Return how many games have a pick."""
        return len(self.layout.picks)


def _signed_in(user: Actor) -> bool:
    """Return whether ``user`` is an active, signed-in member."""
    return user is not None and bool(user.is_authenticated and user.is_active)


def can_view_entry(user: Actor, entry: HumanBracket) -> bool:
    """Return whether ``user`` may open ``entry`` by its link (any signed-in member)."""
    return _signed_in(user)


def can_edit_entry(user: Actor, entry: HumanBracket) -> bool:
    """Return whether ``user`` may change ``entry``: its owner, and no one else."""
    return bool(_signed_in(user) and entry.owner_id == getattr(user, "pk", None))


def require_entry_view(user: Actor, entry: HumanBracket) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may open ``entry``."""
    if not can_view_entry(user, entry):
        raise PermissionDenied


def require_entry_edit(user: Actor, entry: HumanBracket) -> None:
    """Raise ``PermissionDenied`` unless ``user`` owns ``entry``."""
    if not can_edit_entry(user, entry):
        raise PermissionDenied


def picks_visible(user: Actor, entry: HumanBracket, now: datetime) -> bool:
    """Return whether ``user`` may see ``entry``'s picks at ``now``.

    Other members' picks stay hidden until the field locks, so nobody copies a
    bracket. The owner always sees their own.
    """
    return can_edit_entry(user, entry) or now >= entry.field.lock_at


def listed_entries(user: Actor, field: PlayoffField) -> QuerySet[HumanBracket]:
    """Return the entries of ``field`` that may appear in a list for ``user``.

    Instance-public entries, plus the viewer's own. Nothing for anonymous visitors.
    """
    if not _signed_in(user):
        return HumanBracket.objects.none()
    return HumanBracket.objects.filter(field=field).filter(
        Q(visibility=Visibility.INSTANCE_PUBLIC) | Q(owner_id=getattr(user, "pk", None))
    )


def entry_slug(user: User, field: PlayoffField) -> str:
    """Return the slug of ``user``'s entry for ``field`` (one per member and field)."""
    return f"entry-{user.pk}-{field.season_id}-{field.format_slug}"


def default_entry_name(user: User, field: PlayoffField) -> str:
    """Return the name a new entry gets."""
    return f"{user.public_name}'s {field.season_id} bracket"


def current_picks(entry: HumanBracket) -> dict[str, int]:
    """Return ``entry``'s stored picks as ``{slot: team season id}``."""
    return {pick.slot: pick.picked_team_season_id for pick in entry.picks.all()}


def layout_for(entry: HumanBracket) -> EntryLayout:
    """Return the games of ``entry`` from its picks and the field's seeds."""
    return entry_layout(
        field_format(entry.field), field_seeds(entry.field), current_picks(entry)
    )


def save_entry(
    user: User,
    field: PlayoffField,
    picks: Mapping[str, int],
    *,
    name: str = "",
    visibility: str | None = None,
    now: datetime | None = None,
) -> EntrySaved:
    """Save ``user``'s picks for ``field``, replacing what they had.

    ``picks`` maps a slot to the team season picked. A pick that is not one of
    its game's two teams is dropped, and so is any pick that depended on it.
    Only possible before the field's first kickoff, and only once all seeds are
    entered. Raises ``BracketError``.
    """
    if not _signed_in(user):
        raise PermissionDenied
    moment = now or timezone.now()
    fmt = field_format(field)
    seeds = field_seeds(field)
    if set(seeds) != set(range(1, fmt.team_count + 1)):
        raise BracketError(
            f"The field needs all {fmt.team_count} seeds before brackets can be made."
        )
    check_open(field, moment)
    if visibility is not None and visibility not in Visibility.values:
        raise BracketError("Choose who can see the bracket.")
    layout = entry_layout(fmt, seeds, picks)
    try:
        with transaction.atomic():
            # Locked rows: a save racing the first kickoff reads the field again.
            fresh = PlayoffField.objects.select_for_update().get(pk=field.pk)
            check_open(fresh, now or timezone.now())
            entry, created = HumanBracket.objects.get_or_create(
                owner=user,
                field=field,
                defaults={
                    "slug": entry_slug(user, field),
                    "name": name.strip()[:120] or default_entry_name(user, field),
                    "visibility": visibility or Visibility.LINK_ONLY,
                },
            )
            if not created:
                if name.strip():
                    entry.name = name.strip()[:120]
                if visibility is not None:
                    entry.visibility = visibility
                entry.save()
            entry.picks.all().delete()
            HumanBracketPick.objects.bulk_create(
                HumanBracketPick(bracket=entry, slot=slot, picked_team_season_id=team)
                for slot, team in layout.picks.items()
            )
    except IntegrityError:
        raise BracketError(
            "Your bracket was just saved; reload and try again."
        ) from None
    logger.info("Human bracket %s saved with %d picks", entry.pk, len(layout.picks))
    return EntrySaved(entry, layout, created)


def update_entry(
    actor: Actor, entry: HumanBracket, *, name: str, visibility: str
) -> HumanBracket:
    """Rename ``entry`` or change who sees it, at any time. Only its owner may.

    The picks are never touched. Raises ``PermissionDenied`` or ``BracketError``.
    """
    require_entry_edit(actor, entry)
    cleaned = name.strip()
    if not cleaned:
        raise BracketError("Give the bracket a name.")
    if visibility not in Visibility.values:
        raise BracketError("Choose who can see the bracket.")
    entry.name = cleaned[:120]
    entry.visibility = visibility
    entry.save(update_fields=["name", "visibility", "updated_at"])
    logger.info("Human bracket %s settings changed", entry.pk)
    return entry
