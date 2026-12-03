"""Tests for ``/healthz`` and ``/readyz`` and the middleware that serves them."""

import logging
from datetime import datetime, timedelta

import pytest
from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.db import OperationalError
from django.test import Client
from django.test.utils import override_settings

from core.health_paths import HEALTHZ_PATH, READYZ_PATH
from core.middleware.request_id import REQUEST_ID_HEADER
from core.services import readiness
from core.tests.factories import WorkerHeartbeatFactory

# Who might call the endpoints. They are public, so all get the same answer.
CALLERS: tuple[str, ...] = ("anonymous", "user", "staff")


def _client_for(caller: str, django_user_model: type[AbstractBaseUser]) -> Client:
    """Return a test client logged in as ``caller`` (or not, for anonymous)."""
    client = Client()
    if caller != "anonymous":
        user = django_user_model.objects.create_user(
            username=caller, password="unused", is_staff=caller == "staff"
        )
        client.force_login(user)
    return client


class _BrokenConnection:
    """Stands in for ``django.db.connection`` when the database is down."""

    def cursor(self) -> object:
        """Fail as psycopg does when the server is unreachable."""
        raise OperationalError("connection refused")


def test_health_middleware_runs_right_after_request_ids() -> None:
    """Probes get a request id but skip host checks, sessions and auth."""
    assert settings.MIDDLEWARE[:2] == [
        "core.middleware.request_id.RequestIdMiddleware",
        "core.middleware.health_checks.HealthCheckMiddleware",
    ]


def test_healthz_is_ok_without_touching_the_database(client: Client) -> None:
    """Liveness needs no database; pytest-django fails the test if it is used."""
    response = client.get(HEALTHZ_PATH)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "no-cache" in response["Cache-Control"]
    assert REQUEST_ID_HEADER in response


def test_healthz_answers_head(client: Client) -> None:
    """Probes that use HEAD get a 200 too."""
    assert client.head(HEALTHZ_PATH).status_code == 200


@pytest.mark.parametrize("path", [HEALTHZ_PATH, READYZ_PATH])
def test_health_endpoints_refuse_writes(client: Client, path: str) -> None:
    """Only GET and HEAD are allowed, and a POST never needs a CSRF token."""
    assert client.post(path).status_code == 405


@override_settings(ALLOWED_HOSTS=["stats.example.com"])
def test_healthz_answers_probes_on_hosts_outside_allowed_hosts(client: Client) -> None:
    """Docker probes ``localhost``, which production does not list."""
    assert client.get(HEALTHZ_PATH, HTTP_HOST="localhost").status_code == 200


@override_settings(ALLOWED_HOSTS=["stats.example.com"])
def test_other_paths_still_validate_the_host(client: Client) -> None:
    """The bypass is only for the probe paths."""
    assert client.get("/admin/login/", HTTP_HOST="localhost").status_code == 400


def test_paths_with_a_trailing_slash_are_not_probes(client: Client) -> None:
    """Only the exact paths are served by the middleware."""
    assert client.get(HEALTHZ_PATH + "/").status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize("caller", CALLERS)
def test_readyz_is_ok_for_every_caller(
    caller: str, django_user_model: type[AbstractBaseUser], frozen_now: datetime
) -> None:
    """With every dependency up, anyone gets 200 and the list of checks."""
    WorkerHeartbeatFactory(last_run_at=frozen_now - timedelta(seconds=5))
    response = _client_for(caller, django_user_model).get(READYZ_PATH)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {
            "database": {"ok": True},
            "cache": {"ok": True},
            "migrations": {"ok": True},
            "worker": {"ok": True},
        },
    }
    assert "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
@pytest.mark.parametrize("caller", CALLERS)
def test_healthz_is_ok_for_every_caller(
    caller: str, django_user_model: type[AbstractBaseUser]
) -> None:
    """Liveness does not depend on who is asking."""
    response = _client_for(caller, django_user_model).get(HEALTHZ_PATH)
    assert response.status_code == 200


@pytest.mark.django_db
def test_readyz_is_503_with_a_reason_without_a_worker(
    client: Client, frozen_now: datetime
) -> None:
    """No worker heartbeat yet means not ready, and the body says why."""
    response = client.get(READYZ_PATH)
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "worker: no worker heartbeat yet"
    assert body["checks"]["worker"] == {
        "ok": False,
        "reason": "no worker heartbeat yet",
    }
    assert body["checks"]["database"] == {"ok": True}


def test_readyz_names_every_failure_when_the_database_is_down(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database outage fails readiness and explains the skipped checks."""
    monkeypatch.setattr(readiness, "connection", _BrokenConnection())
    response = client.get(READYZ_PATH)
    assert response.status_code == 503
    reason = response.json()["reason"]
    assert reason.startswith("database: database is unreachable; ")
    assert "migrations: skipped" in reason
    assert "worker: skipped" in reason


@pytest.mark.django_db
def test_successful_probes_log_nothing_at_info(
    client: Client, frozen_now: datetime, caplog: pytest.LogCaptureFixture
) -> None:
    """Probes every few seconds must not flood the log."""
    WorkerHeartbeatFactory(last_run_at=frozen_now)
    with caplog.at_level(logging.INFO):
        assert client.get(HEALTHZ_PATH).status_code == 200
        assert client.get(READYZ_PATH).status_code == 200
    assert caplog.records == []


@pytest.mark.django_db
def test_failed_probes_are_logged_as_warnings(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """A failing check is logged, so operators can see why."""
    with caplog.at_level(logging.INFO):
        client.get(READYZ_PATH)
    assert any(
        record.levelno == logging.WARNING and record.name == readiness.__name__
        for record in caplog.records
    )
