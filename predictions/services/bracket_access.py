"""Who may see, make and edit brackets and the playoff field.

The same rules as models and rankings: any signed-in member may open a bracket
by its link, ``link_only`` only keeps it out of lists, only the owner changes
it, and only staff enter or edit the field. Anonymous visitors see nothing.
"""

from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet

from predictions.models import Bracket, PlayoffField
from rankings.models import Visibility
from rankings.services.access import Actor, is_staff


def _signed_in(user: Actor) -> bool:
    """Return whether ``user`` is an active, signed-in member."""
    return user is not None and bool(user.is_authenticated and user.is_active)


def can_view_bracket(user: Actor, bracket: Bracket) -> bool:
    """Return whether ``user`` may open ``bracket`` by its link."""
    return _signed_in(user)


def can_edit_bracket(user: Actor, bracket: Bracket) -> bool:
    """Return whether ``user`` may rename ``bracket`` or change who sees it: its owner."""
    return bool(_signed_in(user) and bracket.owner_id == getattr(user, "pk", None))


def can_edit_field(user: Actor) -> bool:
    """Return whether ``user`` may enter or change a playoff field: staff only."""
    return is_staff(user)


def require_bracket_view(user: Actor, bracket: Bracket) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may open ``bracket``."""
    if not can_view_bracket(user, bracket):
        raise PermissionDenied


def require_bracket_edit(user: Actor, bracket: Bracket) -> None:
    """Raise ``PermissionDenied`` unless ``user`` owns ``bracket``."""
    if not can_edit_bracket(user, bracket):
        raise PermissionDenied


def require_field_edit(user: Actor) -> None:
    """Raise ``PermissionDenied`` unless ``user`` is staff."""
    if not can_edit_field(user):
        raise PermissionDenied


def listed_brackets(user: Actor, field: PlayoffField) -> QuerySet[Bracket]:
    """Return the brackets of ``field`` that may appear in a list for ``user``.

    Instance-public brackets, plus the viewer's own link-only ones (which only
    they see listed). Nothing for anonymous visitors.
    """
    if not _signed_in(user):
        return Bracket.objects.none()
    return Bracket.objects.filter(field=field).filter(
        Q(visibility=Visibility.INSTANCE_PUBLIC) | Q(owner_id=getattr(user, "pk", None))
    )
