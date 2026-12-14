"""A base admin for rows the app owns: staff can look, but not add or change."""

from typing import override

from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest


class ReadOnlyModelAdmin[M: Model](admin.ModelAdmin[M]):
    """Show rows without letting staff create or edit them by hand.

    Used for data the app derives or that has integrity rules (locked models,
    graded results, ballots, secrets), where a hand edit could break them.
    ``allow_delete`` lets staff remove rows that are safe to delete.
    """

    allow_delete = False

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        """Refuse hand-made rows."""
        return False

    @override
    def has_change_permission(self, request: HttpRequest, obj: M | None = None) -> bool:
        """Refuse edits; the change page stays viewable with the view permission."""
        return False

    @override
    def has_delete_permission(self, request: HttpRequest, obj: M | None = None) -> bool:
        """Refuse deletes unless the subclass allows them."""
        return self.allow_delete and super().has_delete_permission(request, obj)
