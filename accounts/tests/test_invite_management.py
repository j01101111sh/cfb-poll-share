"""Tests for the invite management page and its services."""

import logging
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import Invite, User
from accounts.services.invite_management import (
    NEVER_EXPIRES,
    ExpiryPreset,
    InviteStatus,
    can_manage_invites,
    invite_status,
    issue_invite,
    list_invites,
    never_expires,
    revoke_invite,
)
from accounts.services.invites import find_usable_invite, redeem_invite
from accounts.tests.factories import InviteFactory, UserFactory
from accounts.tests.passwords import new_password
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db

URL = reverse("accounts:invites")


def make_manager(*, is_active: bool = True) -> User:
    """Return a non-superuser who holds only the manage-invites permission."""
    user = UserFactory.create(is_active=is_active)
    user.user_permissions.add(Permission.objects.get(codename="manage_invites"))
    return User.objects.get(pk=user.pk)  # fresh instance, no cached permissions


def form_data(**overrides: object) -> dict[str, object]:
    """Return valid create-form data, with ``overrides`` applied."""
    return {"expiry": "7d", "max_uses": 1, "note": "", **overrides}


# --- permission -----------------------------------------------------------


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Signed-out visitors are redirected to the login page."""
    response = client.get(URL)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))


@pytest.mark.parametrize("staff", [False, True])
def test_member_and_plain_staff_get_403(client: Client, staff: bool) -> None:
    """Staff status alone does not grant invite management."""
    client.force_login(UserFactory.create(staff=staff))
    assert client.get(URL).status_code == 403
    assert client.post(URL, form_data()).status_code == 403
    assert Invite.objects.count() == 0


def test_permission_holder_and_superuser_get_page(client: Client) -> None:
    """The permission, or being a superuser, opens the page."""
    for user in (make_manager(), UserFactory.create(superuser=True)):
        client.force_login(user)
        assert client.get(URL).status_code == 200


def test_inactive_permission_holder_is_refused() -> None:
    """A deactivated user never manages invites."""
    user = make_manager(is_active=False)
    assert not can_manage_invites(user)
    with pytest.raises(PermissionDenied):
        list_invites(user)


def test_services_refuse_non_managers() -> None:
    """Permission is enforced in the services too, not only the views."""
    member = UserFactory.create()
    invite = InviteFactory.create()
    with pytest.raises(PermissionDenied):
        issue_invite(member, preset=ExpiryPreset.ONE_DAY, max_uses=1, note="")
    with pytest.raises(PermissionDenied):
        revoke_invite(member, invite.pk)
    invite.refresh_from_db()
    assert invite.revoked_at is None


def test_revoke_requires_permission_and_post(client: Client) -> None:
    """Other users and anonymous visitors cannot revoke; GET is not allowed."""
    invite = InviteFactory.create()
    url = reverse("accounts:invite-revoke", args=[invite.pk])
    assert client.post(url).status_code == 302  # to sign-in
    client.force_login(UserFactory.create(staff=True))
    assert client.post(url).status_code == 403
    client.force_login(make_manager())
    assert client.get(url).status_code == 405
    invite.refresh_from_db()
    assert invite.revoked_at is None


def test_menu_link_only_for_managers(client: Client) -> None:
    """The account drawer links to the page only for people who may use it."""
    client.force_login(UserFactory.create())
    assert URL not in client.get(reverse("accounts:profile")).content.decode()
    client.force_login(make_manager())
    assert URL in client.get(reverse("accounts:profile")).content.decode()


# --- creating --------------------------------------------------------------


@pytest.mark.parametrize(
    ("preset", "delta"),
    [("1d", timedelta(days=1)), ("7d", timedelta(days=7)), ("never", NEVER_EXPIRES)],
)
def test_create_applies_preset_uses_and_note(
    client: Client, frozen_now: datetime, preset: str, delta: timedelta
) -> None:
    """The form creates an invite with the chosen expiry, uses and note."""
    manager = make_manager()
    client.force_login(manager)
    response = client.post(
        URL, form_data(expiry=preset, max_uses=3, note="  For Sam  ")
    )
    assert response.status_code == 200
    invite = Invite.objects.get()
    assert invite.expires_at == frozen_now + delta
    assert invite.max_uses == 3
    assert invite.note == "For Sam"
    assert invite.created_by == manager


def test_link_is_shown_once_with_copy_button(client: Client) -> None:
    """The full link is built from APP_BASE_URL, works, and is not shown again."""
    client.force_login(make_manager())
    response = client.post(URL, form_data())
    html = response.content.decode()
    issued_url = response.context["issued"].url
    assert issued_url.startswith("http://localhost:8000/accounts/invite/")
    assert issued_url in html
    assert 'data-copy-target="invite-link"' in html
    token = issued_url.rstrip("/").rsplit("/", 1)[1]
    assert find_usable_invite(token) is not None
    assert "no-store" in response["Cache-Control"]
    # A later visit cannot recover the token or its hash.
    later = client.get(URL).content.decode()
    assert token not in later
    assert Invite.objects.get().token_hash not in later


def test_link_uses_configured_base_url(client: Client, settings) -> None:  # noqa: ANN001  # pytest-django fixture
    """A different APP_BASE_URL changes the link's origin."""
    settings.APP_BASE_URL = "https://polls.example.org/"
    client.force_login(make_manager())
    response = client.post(URL, form_data())
    assert response.context["issued"].url.startswith(
        "https://polls.example.org/accounts/invite/"
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"expiry": "30d"},
        {"max_uses": 0},
        {"max_uses": 1001},
        {"max_uses": ""},
        {"note": "x" * 201},
    ],
)
def test_invalid_form_creates_nothing(client: Client, bad: dict[str, object]) -> None:
    """Out-of-range values re-show the form with errors and make no invite."""
    client.force_login(make_manager())
    response = client.post(URL, form_data(**bad))
    assert response.status_code == 200
    assert response.context["form"].errors
    assert Invite.objects.count() == 0


def test_creating_does_not_log_the_token(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """The invite token never reaches the logs."""
    client.force_login(make_manager())
    with caplog.at_level(logging.DEBUG):
        response = client.post(URL, form_data())
    token = response.context["issued"].token
    assert token not in caplog.text


def test_single_and_multi_use_invites_redeem_accordingly() -> None:
    """A 2-use invite makes two accounts and a third attempt fails."""
    issued = issue_invite(
        make_manager(), preset=ExpiryPreset.ONE_DAY, max_uses=2, note=""
    )
    for n in range(2):
        redeem_invite(
            issued.token,
            username=f"joiner{n}",
            email=f"joiner{n}@example.com",
            password=new_password(),
        )
    assert find_usable_invite(issued.token) is None


# --- list and revoke -------------------------------------------------------


def test_list_shows_status_uses_expiry_and_note(client: Client) -> None:
    """Each row shows its status, uses, expiry and note."""
    InviteFactory.create(max_uses=5, use_count=2, note="Pat from work")
    client.force_login(make_manager())
    html = client.get(URL).content.decode()
    assert "Active" in html
    assert "Pat from work" in html
    assert "2 of 5" in " ".join(html.split())
    assert "Revoke" in html


def test_empty_list_shows_empty_state(client: Client) -> None:
    """With no invites the page says so."""
    client.force_login(make_manager())
    assert "No invites yet" in client.get(URL).content.decode()


def test_list_is_newest_first() -> None:
    """The newest invite comes first."""
    older = InviteFactory.create()
    newer = InviteFactory.create()
    assert [i.pk for i in list_invites(make_manager())] == [newer.pk, older.pk]


def test_never_label(client: Client) -> None:
    """An invite made with the "never" preset shows Never, not a year 2126 date."""
    issued = issue_invite(
        make_manager(), preset=ExpiryPreset.NEVER, max_uses=1, note=""
    )
    assert never_expires(issued.invite)
    client.force_login(make_manager())
    html = client.get(URL).content.decode()
    assert "Never" in html
    assert str(issued.invite.expires_at.year) not in html


def test_status_values(frozen_now: datetime) -> None:
    """Revoked outranks expired, which outranks used up."""
    now = timezone.now()
    assert invite_status(InviteFactory.build(), now) is InviteStatus.ACTIVE
    used = InviteFactory.build(max_uses=1, use_count=1)
    assert invite_status(used, now) is InviteStatus.USED_UP
    unlimited = InviteFactory.build(max_uses=None, use_count=99)
    assert invite_status(unlimited, now) is InviteStatus.ACTIVE
    expired = InviteFactory.build(expires_at=now - timedelta(seconds=1))
    assert invite_status(expired, now) is InviteStatus.EXPIRED
    both = InviteFactory.build(expires_at=now - timedelta(days=1), revoked_at=now)
    assert invite_status(both, now) is InviteStatus.REVOKED


def test_revoke_stops_the_link_and_keeps_accounts(client: Client) -> None:
    """Revoking disables the link; accounts already made stay."""
    manager = make_manager()
    issued = issue_invite(manager, preset=ExpiryPreset.ONE_DAY, max_uses=2, note="")
    joined = redeem_invite(
        issued.token,
        username="early",
        email="early@example.com",
        password=new_password(),
    )
    client.force_login(manager)
    response = client.post(
        reverse("accounts:invite-revoke", args=[issued.invite.pk]), follow=True
    )
    assert response.redirect_chain[-1][0] == URL
    assert "The invite was revoked." in response.content.decode()
    assert find_usable_invite(issued.token) is None
    assert "Revoked" in response.content.decode()
    assert User.objects.filter(pk=joined.pk).exists()


def test_revoke_twice_keeps_first_timestamp(frozen_now: datetime) -> None:
    """Revoking again changes nothing."""
    manager = make_manager()
    invite = InviteFactory.create()
    first = revoke_invite(manager, invite.pk)
    assert first is not None
    stamp = first.revoked_at
    assert stamp == frozen_now
    again = revoke_invite(manager, invite.pk)
    assert again is not None
    assert again.revoked_at == stamp


def test_revoke_unknown_invite_is_404(client: Client) -> None:
    """A missing invite id answers 404."""
    client.force_login(make_manager())
    response = client.post(reverse("accounts:invite-revoke", args=[999_999]))
    assert response.status_code == 404


def test_page_warns_when_signup_is_disabled(client: Client) -> None:
    """In disabled mode the page says links will not work."""
    SiteSettingFactory.create(key="REGISTRATION_MODE", value="disabled")
    client.force_login(make_manager())
    assert "Signup is closed" in client.get(URL).content.decode()


def test_page_has_no_inline_script_or_style(client: Client) -> None:
    """The strict CSP forbids inline script and style attributes."""
    client.force_login(make_manager())
    html = client.post(URL, form_data()).content.decode()
    assert "<script>" not in html
    assert ' style="' not in html
