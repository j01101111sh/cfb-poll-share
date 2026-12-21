"""Base admins for the few models staff may edit by hand."""

from typing import override

from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest


class WritableModelAdmin[M: Model](admin.ModelAdmin[M]):
    """An admin that allows hand edits; every use must say why in ``writable_reason``.

    Admins are read-only by default (``ReadOnlyModelAdmin``). A subclass of this
    one is an explicit exception, and ``test_admin_registry`` fails if it leaves
    ``writable_reason`` empty.
    """

    writable_reason = ""


class LimitedEditModelAdmin[M: Model](WritableModelAdmin[M]):
    """Let staff change only ``editable_fields`` (a moderation flag, say).

    Every other field is read-only and rows cannot be added. Deleting follows
    Django's default permission, as it did before.
    """

    editable_fields: tuple[str, ...] = ()

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        """Refuse hand-made rows: the site creates them."""
        return False

    @override
    def get_readonly_fields(
        self, request: HttpRequest, obj: M | None = None
    ) -> tuple[str, ...]:
        """Freeze every model field except ``editable_fields``."""
        frozen = [
            f.name
            for f in self.model._meta.fields
            if f.name not in self.editable_fields
        ]
        extra = [str(f) for f in super().get_readonly_fields(request, obj)]
        return tuple(dict.fromkeys([*frozen, *extra]))
