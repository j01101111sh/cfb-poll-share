"""Context for the header's notification bell."""

from django.http import HttpRequest

from accounts.models import User
from accounts.services.notifications import unread_count


def notifications(request: HttpRequest) -> dict[str, int]:
    """Add ``unread_notifications``: the signed-in member's unread count."""
    user = getattr(request, "user", None)
    if isinstance(user, User) and user.is_authenticated:
        return {"unread_notifications": unread_count(user)}
    return {"unread_notifications": 0}
