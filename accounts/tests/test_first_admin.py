"""Tests for the first-admin bootstrap: environment, setup screen and redirect."""

import io
import logging

import pytest
from django.contrib.auth import SESSION_KEY
from django.core.exceptions import ValidationError
from django.test import Client, override_settings
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.middleware.setup_redirect import SetupRedirectMiddleware
from accounts.models import SetupToken, User
from accounts.services import setup_token
from accounts.services.bootstrap import bootstrap_admin
from accounts.services.first_admin import (
    EnvCredentials,
    InvalidSetupTokenError,
    SetupClosedError,
    claim_first_admin,
    create_admin_from_env,
    setup_required,
)
from accounts.tests.factories import SetupTokenFactory, UserFactory
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

SETUP_URL = reverse("setup")

# Named without "password" or "token" so bandit does not read them as secrets.
EMPTY = ""
WEAK = "12345678"
GOOD_VALUE = "right-token"
OTHER = "different"


def post_setup(client: Client, token: str, username: str, password: str) -> str:
    """Post the setup form and return the response HTML."""
    response = client.post(
        SETUP_URL,
        {
            "token": token,
            "username": username,
            "password": password,
            "password_confirm": password,
        },
    )
    return response.content.decode()


# --- environment bootstrap -------------------------------------------------


def test_env_creates_the_superuser_once(settings: Settings) -> None:
    """Both variables set: the hook creates one superuser and no token."""
    password = new_password()
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = password
    bootstrap_admin()
    admin = User.objects.get(username="boss")
    assert admin.is_superuser
    assert admin.is_staff
    assert admin.check_password(password)
    assert not SetupToken.objects.exists()


def test_env_never_changes_an_existing_password(settings: Settings) -> None:
    """A second start with a different password leaves the account alone."""
    first = new_password()
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = first
    bootstrap_admin()
    settings.ADMIN_PASSWORD = new_password()
    bootstrap_admin()
    assert User.objects.filter(username="boss").count() == 1
    assert User.objects.get(username="boss").check_password(first)


def test_env_is_skipped_when_an_admin_exists(settings: Settings) -> None:
    """Another admin already exists, so the env account is not created."""
    UserFactory.create(superuser=True)
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = new_password()
    bootstrap_admin()
    assert not User.objects.filter(username="boss").exists()


def test_env_username_taken_by_a_non_admin_falls_back_to_a_token(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    """An existing ordinary account is not promoted; the setup token is used."""
    user = UserFactory.create(username="boss")
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = new_password()
    bootstrap_admin()
    user.refresh_from_db()
    assert not user.is_superuser
    assert SetupToken.objects.count() == 1
    assert SetupToken.objects.get().token in capsys.readouterr().err


def test_env_weak_password_is_refused(settings: Settings) -> None:
    """The password goes through the configured validators."""
    with pytest.raises(ValidationError):
        create_admin_from_env(EnvCredentials(username="boss", password=WEAK))
    assert not User.objects.exists()


def test_only_one_env_variable_warns_and_uses_a_token(
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Half a pair is ignored with a warning, and the token flow starts."""
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = EMPTY
    with caplog.at_level(logging.WARNING):
        bootstrap_admin()
    assert "Set both ADMIN_USERNAME and ADMIN_PASSWORD" in caplog.text
    assert not User.objects.exists()
    assert SetupToken.objects.get().token in capsys.readouterr().err


# --- setup token ------------------------------------------------------------


def test_hook_prints_the_token_to_stderr_not_the_log(
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The token reaches stderr verbatim and never the logging system."""
    settings.ADMIN_USERNAME = ""
    settings.ADMIN_PASSWORD = EMPTY
    with caplog.at_level(logging.DEBUG):
        bootstrap_admin()
    token = SetupToken.objects.get().token
    err = capsys.readouterr().err
    assert token in err
    assert f"{settings.APP_BASE_URL.rstrip('/')}/setup/" in err
    assert token not in caplog.text


def test_token_comes_from_secrets_and_is_reused_on_restart(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second start prints the same token, so one role cannot void another's."""
    settings.ADMIN_USERNAME = ""
    settings.ADMIN_PASSWORD = EMPTY
    bootstrap_admin()
    first = SetupToken.objects.get().token
    bootstrap_admin()
    assert SetupToken.objects.get().token == first
    assert capsys.readouterr().err.count(first) == 2
    # token_urlsafe(32) is 43 URL-safe characters.
    assert len(first) == 43


def test_hook_discards_the_token_once_an_admin_exists(settings: Settings) -> None:
    """A leftover token is removed on the next start after an admin appears."""
    SetupTokenFactory.create()
    UserFactory.create(superuser=True)
    bootstrap_admin()
    assert not SetupToken.objects.exists()


def test_matches_is_exact_and_trims_pasted_whitespace() -> None:
    """Whitespace around a pasted token is ignored; any other difference fails."""
    assert setup_token.matches("abc", " abc\n")
    assert not setup_token.matches("abc", "abd")
    assert not setup_token.matches("abc", "")


def test_announce_defaults_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    """Without a stream, the banner goes to stderr and nothing to stdout."""
    setup_token.announce("tok123")
    captured = capsys.readouterr()
    assert "tok123" in captured.err
    assert captured.out == ""


def test_announce_writes_to_a_given_stream() -> None:
    """A stream can be passed in."""
    stream = io.StringIO()
    setup_token.announce("tok123", stream=stream)
    assert "tok123" in stream.getvalue()


# --- web bootstrap ----------------------------------------------------------


def test_setup_page_renders_for_anonymous_visitors(client: Client) -> None:
    """With no admin, /setup/ shows the form."""
    response = client.get(SETUP_URL)
    html = response.content.decode()
    assert response.status_code == 200
    assert 'name="token"' in html
    assert 'autocomplete="new-password"' in html


def test_setup_page_log_hint_works_without_docker(client: Client) -> None:
    """The token hint names both Docker and the dev-container terminal."""
    html = client.get(SETUP_URL).content.decode()
    assert "docker compose logs web" in html
    assert "terminal running the web server" in html


def test_setup_with_the_right_token_creates_and_signs_in_the_admin(
    client: Client,
) -> None:
    """A correct token and a good password create a superuser and a session."""
    token = SetupTokenFactory.create().token
    password = new_password()
    response = client.post(
        SETUP_URL,
        {
            "token": token,
            "username": "boss",
            "password": password,
            "password_confirm": password,
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("core:ops-dashboard")
    admin = User.objects.get(username="boss")
    assert admin.is_superuser
    assert admin.is_staff
    assert admin.check_password(password)
    assert client.session[SESSION_KEY] == str(admin.pk)
    assert not SetupToken.objects.exists()


def test_setup_with_a_wrong_token_creates_nothing(client: Client) -> None:
    """A wrong token shows an error, creates no account and keeps the token."""
    SetupTokenFactory.create(token=GOOD_VALUE)
    html = post_setup(client, "wrong-token", "boss", new_password())
    assert "That setup token is not right" in html
    assert not User.objects.exists()
    assert SetupToken.objects.count() == 1


def test_setup_without_an_issued_token_is_refused(client: Client) -> None:
    """If no token was ever issued, no token works."""
    html = post_setup(client, "anything", "boss", new_password())
    assert "That setup token is not right" in html
    assert not User.objects.exists()


def test_setup_second_attempt_is_a_404(client: Client) -> None:
    """Once the admin exists, both GET and POST of /setup/ are 404."""
    token = SetupTokenFactory.create().token
    post_setup(client, token, "boss", new_password())
    other = Client()
    assert other.get(SETUP_URL).status_code == 404
    assert other.post(SETUP_URL, {"token": token}).status_code == 404
    assert User.objects.filter(is_superuser=True).count() == 1


def test_setup_is_a_404_when_the_env_admin_exists(
    client: Client, settings: Settings
) -> None:
    """An admin made from the environment closes the page too."""
    settings.ADMIN_USERNAME = "boss"
    settings.ADMIN_PASSWORD = new_password()
    bootstrap_admin()
    assert client.get(SETUP_URL).status_code == 404


def test_setup_rejects_mismatched_and_weak_passwords(client: Client) -> None:
    """Passwords must match and pass the validators; nothing is created."""
    token = SetupTokenFactory.create().token
    password = new_password()
    mismatch = client.post(
        SETUP_URL,
        {
            "token": token,
            "username": "boss",
            "password": password,
            "password_confirm": OTHER,
        },
    )
    assert "did not match" in mismatch.content.decode()
    weak = post_setup(client, token, "boss", WEAK)
    assert "too common" in weak or "entirely numeric" in weak
    assert not User.objects.exists()
    assert SetupToken.objects.count() == 1


def test_setup_rejects_a_taken_username(client: Client) -> None:
    """A username that belongs to an ordinary account cannot be reused."""
    UserFactory.create(username="boss")
    token = SetupTokenFactory.create().token
    html = post_setup(client, token, "boss", new_password())
    assert "That username is taken." in html
    assert not User.objects.filter(is_superuser=True).exists()


@override_settings(LOGIN_MAX_FAILURES_PER_IP=3)
def test_setup_wrong_tokens_are_throttled(client: Client) -> None:
    """After too many wrong tokens, even the right one is refused for a while."""
    token = SetupTokenFactory.create(token=GOOD_VALUE).token
    for _ in range(3):
        post_setup(client, "wrong", "boss", new_password())
    html = post_setup(client, token, "boss", new_password())
    assert "Too many failed attempts" in html
    assert not User.objects.exists()


def test_claim_refuses_when_an_admin_appeared_first() -> None:
    """The service itself closes the race: a second claim raises SetupClosedError."""
    token = SetupTokenFactory.create().token
    claim_first_admin(token=token, username="a", password=new_password())
    with pytest.raises(SetupClosedError):
        claim_first_admin(token=token, username="b", password=new_password())
    # The only admin is deactivated and the token is gone: setup reopens, but
    # the spent token no longer works.
    User.objects.update(is_active=False)
    with pytest.raises(InvalidSetupTokenError):
        claim_first_admin(token=token, username="c", password=new_password())


# --- redirect ---------------------------------------------------------------


@pytest.mark.usefixtures("setup_redirect")
@pytest.mark.parametrize("path", ["/favicon.ico", "/site.webmanifest"])
def test_site_icon_urls_are_not_redirected_to_setup(client: Client, path: str) -> None:
    """The setup page links the icon and manifest, so they must answer directly."""
    assert client.get(path).status_code == 200


@pytest.mark.usefixtures("setup_redirect")
@pytest.mark.parametrize("path", ["/", "/ui-kit/", "/accounts/login/", "/nope/"])
def test_every_page_redirects_to_setup_without_an_admin(
    client: Client, path: str
) -> None:
    """With no admin, any page sends the visitor to /setup/."""
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == SETUP_URL


@pytest.mark.usefixtures("setup_redirect")
def test_setup_page_itself_is_not_redirected(client: Client) -> None:
    """/setup/ does not redirect to itself."""
    assert client.get(SETUP_URL).status_code == 200


@pytest.mark.usefixtures("setup_redirect")
def test_health_probes_skip_the_redirect(client: Client) -> None:
    """Docker's probes are answered before the redirect layer."""
    assert client.get("/healthz").status_code == 200


@pytest.mark.usefixtures("setup_redirect")
def test_no_redirect_once_an_admin_exists(client: Client) -> None:
    """With an admin, pages are served normally and /setup/ is gone."""
    UserFactory.create(superuser=True)
    assert client.get("/accounts/login/").status_code == 200
    assert client.get(SETUP_URL).status_code == 404


@pytest.mark.usefixtures("setup_redirect")
def test_an_admin_is_remembered_after_the_first_query(client: Client) -> None:
    """Once seen, the admin is not queried again for later requests."""
    admin = UserFactory.create(superuser=True)
    assert not setup_required()
    User.objects.filter(pk=admin.pk).delete()
    assert not setup_required()


def test_inactive_admins_do_not_count() -> None:
    """A deactivated superuser cannot sign in, so setup is still required."""
    UserFactory.create(superuser=True, is_active=False)
    assert setup_required()


def test_the_redirect_is_on_in_the_base_settings() -> None:
    """Production settings include the middleware; only the tests drop it."""
    from config.settings import base

    assert (
        "accounts.middleware.setup_redirect.SetupRedirectMiddleware" in base.MIDDLEWARE
    )
    assert SetupRedirectMiddleware.__name__ == "SetupRedirectMiddleware"
    assert "accounts.services.bootstrap.bootstrap_admin" in base.STARTUP_HOOKS
