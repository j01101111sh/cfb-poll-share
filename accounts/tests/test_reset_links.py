"""Tests for issuing and redeeming reset links (service layer)."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import override_settings
from django.utils import timezone

from accounts.models import PasswordResetLink, User
from accounts.services.reset_links import (
    find_usable_link,
    hash_token,
    issue_link_as_staff,
    issue_reset_link,
    redeem_link,
)
from accounts.tests.factories import PasswordResetLinkFactory, UserFactory
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db


def token_of(url: str) -> str:
    """Return the token at the end of a reset URL."""
    return url.rstrip("/").rsplit("/", 1)[1]


def set_password_to(password: str):  # noqa: ANN201  # returns a closure
    """Return an ``apply`` callback that sets ``password``."""

    def apply(user: User) -> None:
        """Set the password and save only that column."""
        user.set_password(password)
        user.save(update_fields=["password"])

    return apply


def test_issue_stores_only_the_hash(frozen_now) -> None:  # noqa: ANN001  # fixture yields a datetime
    """The database never holds the token that is in the URL."""
    user = UserFactory.create()
    issued = issue_reset_link(user)
    token = token_of(issued.url)
    assert issued.link.token_hash == hash_token(token)
    assert token not in issued.link.token_hash
    assert not PasswordResetLink.objects.filter(token_hash=token).exists()
    assert issued.url.startswith("http://localhost:8000/accounts/reset/")


def test_tokens_are_long_and_distinct() -> None:
    """Each link gets its own unguessable token."""
    user = UserFactory.create()
    first = token_of(issue_reset_link(user).url)
    second = token_of(issue_reset_link(user).url)
    assert first != second
    assert len(first) >= 40


def test_link_expires_after_24_hours(frozen_now) -> None:  # noqa: ANN001  # fixture yields a datetime
    """``expires_at`` is exactly a day out."""
    issued = issue_reset_link(UserFactory.create())
    assert issued.link.expires_at == frozen_now + timedelta(hours=24)


def test_link_works_until_it_expires(clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """A link is usable at 23h59 and dead at 24h."""
    token = token_of(issue_reset_link(UserFactory.create()).url)
    clock.shift(timedelta(hours=23, minutes=59))
    assert find_usable_link(token) is not None
    clock.shift(timedelta(minutes=1))
    assert find_usable_link(token) is None


def test_redeem_sets_the_password_once() -> None:
    """The second use of the same link fails and changes nothing."""
    user = UserFactory.create()
    token = token_of(issue_reset_link(user).url)
    first, second = new_password(), new_password()
    assert redeem_link(token, set_password_to(first)) is True
    assert redeem_link(token, set_password_to(second)) is False
    user.refresh_from_db()
    assert user.check_password(first)
    assert not user.check_password(second)


def test_redeem_after_expiry_fails(clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """An expired link cannot be redeemed."""
    user = UserFactory.create()
    token = token_of(issue_reset_link(user).url)
    clock.shift(timedelta(hours=25))
    assert redeem_link(token, set_password_to(new_password())) is False


def test_failed_apply_leaves_the_link_usable() -> None:
    """If setting the password raises, the link is not spent."""
    token = token_of(issue_reset_link(UserFactory.create()).url)

    def boom(user: User) -> None:
        """Fail the way a broken save would."""
        raise RuntimeError("save failed")

    with pytest.raises(RuntimeError):
        redeem_link(token, boom)
    assert find_usable_link(token) is not None


def test_unknown_token_is_not_usable() -> None:
    """Garbage tokens find nothing."""
    assert find_usable_link("nope") is None
    assert redeem_link("nope", set_password_to(new_password())) is False


def test_inactive_user_cannot_use_a_link() -> None:
    """Deactivating an account kills its outstanding links."""
    user = UserFactory.create()
    token = token_of(issue_reset_link(user).url)
    User.objects.filter(pk=user.pk).update(is_active=False)
    assert find_usable_link(token) is None
    assert redeem_link(token, set_password_to(new_password())) is False


def test_new_link_replaces_the_unused_one() -> None:
    """Only the newest link for a user works."""
    user = UserFactory.create()
    old = token_of(issue_reset_link(user).url)
    new = token_of(issue_reset_link(user).url)
    assert find_usable_link(old) is None
    assert find_usable_link(new) is not None


def test_used_links_are_kept_for_the_record() -> None:
    """Issuing again does not delete a link that was already used."""
    user = UserFactory.create()
    token = token_of(issue_reset_link(user).url)
    redeem_link(token, set_password_to(new_password()))
    issue_reset_link(user)
    assert (
        PasswordResetLink.objects.filter(user=user, used_at__isnull=False).count() == 1
    )


def test_expired_unused_link_helper_matches_model() -> None:
    """``is_usable`` is false for used and expired rows."""
    now = timezone.now()
    live = PasswordResetLinkFactory.build(expires_at=now + timedelta(hours=1))
    used = PasswordResetLinkFactory.build(
        expires_at=now + timedelta(hours=1), used_at=now
    )
    dead = PasswordResetLinkFactory.build(expires_at=now - timedelta(seconds=1))
    assert live.is_usable(now)
    assert not used.is_usable(now)
    assert not dead.is_usable(now)
    assert str(live).startswith("Reset link for user")


@override_settings(PASSWORD_RESET_TIMEOUT=60)
def test_lifetime_follows_the_setting(frozen_now) -> None:  # noqa: ANN001  # fixture yields a datetime
    """The 24 hours is the default of ``PASSWORD_RESET_TIMEOUT``, not hardcoded."""
    issued = issue_reset_link(UserFactory.create())
    assert issued.link.expires_at == frozen_now + timedelta(seconds=60)


def test_staff_with_permission_can_issue_a_link() -> None:
    """A superuser can reset a member."""
    member = UserFactory.create()
    issued = issue_link_as_staff(UserFactory.create(superuser=True), member)
    assert issued.link.created_by is not None
    assert issued.link.user == member


def test_plain_staff_without_the_permission_is_refused() -> None:
    """Staff status alone is not enough; the user permission is needed."""
    with pytest.raises(PermissionDenied):
        issue_link_as_staff(UserFactory.create(staff=True), UserFactory.create())


def test_non_staff_and_anonymous_style_users_are_refused() -> None:
    """A member cannot issue links."""
    with pytest.raises(PermissionDenied):
        issue_link_as_staff(UserFactory.create(), UserFactory.create())


def test_only_a_superuser_may_reset_a_superuser() -> None:
    """A staff member with the permission still cannot take over a superuser."""
    from django.contrib.auth.models import Permission

    staff = UserFactory.create(staff=True)
    staff.user_permissions.add(Permission.objects.get(codename="change_user"))
    staff = User.objects.get(pk=staff.pk)
    boss = UserFactory.create(superuser=True)
    with pytest.raises(PermissionDenied):
        issue_link_as_staff(staff, boss)
    assert issue_link_as_staff(staff, UserFactory.create()).link.user.pk != boss.pk
