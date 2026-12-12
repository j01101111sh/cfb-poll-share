"""Which kinds of notification a member wants."""

from dataclasses import dataclass

from django.db import transaction

from accounts.models import NotificationKind, NotificationPreference, User
from accounts.services.notifications import kind_allowed


@dataclass(frozen=True, slots=True)
class KindChoice:
    """One kind a member can switch on or off."""

    kind: str
    label: str
    enabled: bool


def kinds_for(user: User) -> list[NotificationKind]:
    """Return the kinds ``user`` can receive, in display order."""
    return [kind for kind in NotificationKind if kind_allowed(user, kind)]


def choices_for(user: User) -> list[KindChoice]:
    """Return each kind ``user`` can receive with whether it is on."""
    off = set(
        NotificationPreference.objects.filter(user=user, enabled=False).values_list(
            "kind", flat=True
        )
    )
    return [
        KindChoice(
            kind=kind.value, label=str(kind.label), enabled=kind.value not in off
        )
        for kind in kinds_for(user)
    ]


def save_choices(user: User, enabled_kinds: set[str]) -> None:
    """Make exactly ``enabled_kinds`` the kinds ``user`` receives.

    Kinds ``user`` cannot receive are ignored, so a posted form cannot set them.
    """
    with transaction.atomic():
        for kind in kinds_for(user):
            NotificationPreference.objects.update_or_create(
                user=user,
                kind=kind.value,
                defaults={"enabled": kind.value in enabled_kinds},
            )
