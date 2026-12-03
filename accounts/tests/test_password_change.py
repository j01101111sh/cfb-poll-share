"""Tests for changing your own password."""

import pytest
from django.contrib.auth import SESSION_KEY
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

URL = reverse("accounts:password-change")


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Signed-out visitors are redirected to the login page with ``next``."""
    response = client.get(URL)
    assert response.status_code == 302
    assert response["Location"] == f"{reverse('accounts:login')}?next={URL}"


@pytest.mark.parametrize("staff", [False, True])
def test_any_signed_in_user_sees_the_form(client: Client, staff: bool) -> None:
    """Members and staff both get the form for their own account."""
    client.force_login(UserFactory.create(staff=staff))
    response = client.get(URL)
    assert response.status_code == 200
    assert 'autocomplete="new-password"' in response.content.decode()


def test_changing_the_password_works_and_keeps_the_session(client: Client) -> None:
    """The new password is saved and the user stays signed in."""
    user = UserFactory.create()
    client.force_login(user)
    new = new_password()
    response = client.post(
        URL,
        {
            "old_password": DEFAULT_PASSWORD,
            "new_password1": new,
            "new_password2": new,
        },
    )
    assert response.status_code == 302
    user.refresh_from_db()
    assert user.check_password(new)
    assert SESSION_KEY in client.session


def test_other_sessions_are_signed_out(client: Client) -> None:
    """A second browser's session stops working after the change."""
    user = UserFactory.create()
    other = Client()
    other.force_login(user)
    client.force_login(user)
    new = new_password()
    client.post(
        URL,
        {
            "old_password": DEFAULT_PASSWORD,
            "new_password1": new,
            "new_password2": new,
        },
    )
    assert other.get(URL).status_code == 302


def test_wrong_current_password_changes_nothing(client: Client) -> None:
    """A bad current password shows an error and keeps the old one."""
    user = UserFactory.create()
    client.force_login(user)
    new = new_password()
    response = client.post(
        URL,
        {
            "old_password": new_password(),
            "new_password1": new,
            "new_password2": new,
        },
    )
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()
    assert User.objects.get(pk=user.pk).check_password(DEFAULT_PASSWORD)


def test_weak_new_password_is_rejected(client: Client) -> None:
    """The configured validators run."""
    user = UserFactory.create()
    client.force_login(user)
    response = client.post(
        URL,
        {
            "old_password": DEFAULT_PASSWORD,
            "new_password1": "12345678",
            "new_password2": "12345678",
        },
    )
    assert response.status_code == 200
    assert User.objects.get(pk=user.pk).check_password(DEFAULT_PASSWORD)
