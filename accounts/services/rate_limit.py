"""Fixed-window failure counters kept in the cache (Redis in production)."""

import hashlib
import logging
from dataclasses import dataclass

from django.core.cache import cache

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class FailureLimit:
    """How many failures one kind of subject may have in a window.

    ``scope`` names the counter family, such as ``login-ip`` or
    ``login-user``, so different limits never share counters.
    """

    scope: str
    max_failures: int
    window_seconds: int

    def _key(self, subject: str) -> str:
        """Return the cache key for ``subject``.

        The subject is hashed so any text, such as an odd username, is a safe
        key and no raw username lands in the cache.
        """
        digest = hashlib.sha256(subject.encode()).hexdigest()
        return f"failures:{self.scope}:{digest}"

    def is_blocked(self, subject: str) -> bool:
        """Return whether ``subject`` has used up its failures in the window."""
        return int(cache.get(self._key(subject), 0)) >= self.max_failures

    def record(self, subject: str) -> int:
        """Count one failure for ``subject`` and return the new total.

        The first failure starts the window; later ones do not extend it, so a
        lockout always ends ``window_seconds`` after the first failure.
        """
        key = self._key(subject)
        cache.add(key, 0, timeout=self.window_seconds)
        try:
            return int(cache.incr(key))
        except ValueError:
            # The key expired between add() and incr(); start a new window.
            cache.set(key, 1, timeout=self.window_seconds)
            return 1

    def clear(self, subject: str) -> None:
        """Forget ``subject``'s failures, after a success."""
        cache.delete(self._key(subject))
