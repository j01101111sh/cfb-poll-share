"""The one-time token that proves a visitor controls the server's log."""

from typing import override

from django.db import models


class SetupToken(models.Model):
    """A token printed to the container log until the first admin exists.

    The startup hook keeps at most one row. The token is stored as written
    because every container role prints it at start, so a restart must show the
    same value rather than invalidate the one the host already copied. The row
    is deleted as soon as an admin exists.
    """

    token = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @override
    def __str__(self) -> str:
        """Describe the row without revealing the token."""
        return f"Setup token created {self.created_at:%Y-%m-%d %H:%M}"
