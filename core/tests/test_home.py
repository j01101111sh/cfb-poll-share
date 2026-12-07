"""Tests for the site root, which login and first-admin setup redirect to."""

import pytest
from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.test import Client
from django.urls import reverse

CALLERS: tuple[str, ...] = ("anonymous", "user", "staff")


@pytest.mark.django_db
@pytest.mark.parametrize("caller", CALLERS)
def test_root_redirects_to_rankings(
    caller: str, django_user_model: type[AbstractBaseUser]
) -> None:
    """Everyone who opens ``/`` is sent to the rankings gallery, not a 404."""
    client = Client()
    if caller != "anonymous":
        client.force_login(
            django_user_model.objects.create_user(
                username=caller, is_staff=caller == "staff"
            )
        )
    response = client.get("/")
    assert response.status_code == 302
    assert response["Location"] == reverse("rankings:index")


def test_login_redirect_url_resolves() -> None:
    """The post-login and post-setup landing page is a real route."""
    assert Client().get(settings.LOGIN_REDIRECT_URL).status_code != 404
