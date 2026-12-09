"""The two things an owner may still change on a locked bracket: name and who sees it."""

import logging

from predictions.exceptions import BracketError
from predictions.models import Bracket
from predictions.services.bracket_access import require_bracket_edit
from rankings.models import Visibility
from rankings.services.access import Actor

logger = logging.getLogger(__name__)


def update_bracket(
    actor: Actor, bracket: Bracket, *, name: str, visibility: str
) -> Bracket:
    """Rename ``bracket`` or change its visibility. Only its owner may.

    The picks, the field and the lock are never touched. Raises
    ``PermissionDenied`` for anyone else and ``BracketError`` for a bad value.
    """
    require_bracket_edit(actor, bracket)
    cleaned = name.strip()
    if not cleaned:
        raise BracketError("Give the bracket a name.")
    if visibility not in Visibility.values:
        raise BracketError("Choose who can see the bracket.")
    bracket.name = cleaned[:120]
    bracket.visibility = visibility
    bracket.save(update_fields=["name", "visibility"])
    logger.info("Bracket %s settings changed", bracket.pk)
    return bracket
