"""Tests for sign-in failures logged outside the sign-in page."""

import logging

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db


def test_failed_admin_login_is_logged_without_credentials(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """A bad Django admin sign-in logs a warning with the IP only."""
    password = new_password()
    with caplog.at_level(logging.WARNING, logger="accounts.services.audit_log"):
        client.post(
            reverse("admin:login"),
            {"username": "mallory", "password": password},
        )
    assert "Sign-in failed: ip=127.0.0.1" in caplog.text
    assert "mallory" not in caplog.text
    assert password not in caplog.text
