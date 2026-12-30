"""Tests that the Compose files keep the shape E2-03 set up.

These parse ``compose.yaml`` and ``compose.dev.yaml`` as YAML, so they run
without Docker. The anchors and merge keys the files use are resolved by the
YAML loader, so each service is checked as Compose sees it, except for the
override merge, which ``_dev_service`` repeats for the keys these tests read.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings

import config.gunicorn
from config.entrypoint import ROLES
from config.env import env

BASE_DIR = Path(settings.BASE_DIR)
COMPOSE = BASE_DIR / "compose.yaml"
COMPOSE_DEV = BASE_DIR / "compose.dev.yaml"
APP_SERVICES: tuple[str, ...] = ("web", "worker", "scheduler")
BACKING_SERVICES: tuple[str, ...] = ("postgres", "redis")
# The image is the one E2-05 publishes; the tag defaults to a release.
IMAGE = re.compile(
    r"^ghcr\.io/j01101111sh/cfb-poll-share:\$\{IMAGE_TAG:-(?P<tag>[^}]+)\}$"
)
# Where E3-02 keeps generated secret keys (DATA_DIR) inside the container.
DATA_DIR = "/data"
_DURATION = re.compile(r"^(?:(?P<m>\d+)m)?(?:(?P<s>\d+)s)?$")


def _load(path: Path) -> dict[str, Any]:
    """Return the parsed Compose file at ``path``."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _services() -> dict[str, dict[str, Any]]:
    """Return the services of ``compose.yaml``, keyed by name."""
    return _load(COMPOSE)["services"]


def _dev_services() -> dict[str, dict[str, Any]]:
    """Return the services of ``compose.dev.yaml`` alone, keyed by name."""
    return _load(COMPOSE_DEV)["services"]


def _seconds(duration: str) -> int:
    """Return a Compose duration such as ``1m30s`` in seconds."""
    match = _DURATION.match(duration)
    assert match is not None, f"unsupported duration {duration!r}"
    return int(match["m"] or 0) * 60 + int(match["s"] or 0)


def _default(value: str) -> str:
    """Return the default of a ``${NAME:-default}`` interpolation, or ``value`` itself."""
    match = re.fullmatch(r"\$\{\w+:-(?P<default>[^}]*)\}", value)
    return str(match["default"]) if match else value


def _project_version() -> str:
    """Return the version in ``pyproject.toml``."""
    with (BASE_DIR / "pyproject.toml").open("rb") as file:
        return str(tomllib.load(file)["project"]["version"])


def test_stack_has_three_roles_and_two_backing_services() -> None:
    """The default stack is web, worker, scheduler, Postgres and Redis.

    Services that name a profile, such as ``backup``, are opt-in and do not run
    on a plain ``docker compose up``.
    """
    default = {
        name for name, service in _services().items() if "profiles" not in service
    }
    assert default == {*APP_SERVICES, *BACKING_SERVICES}


@pytest.mark.parametrize("service", APP_SERVICES)
def test_roles_share_one_image_and_pick_their_role(service: str) -> None:
    """Each application service runs the shared image with its role as the command."""
    definition = _services()[service]
    assert IMAGE.match(definition["image"])
    assert definition["command"] == service
    assert service in ROLES
    assert "build" not in definition


def test_image_defaults_to_the_release_tag_not_latest() -> None:
    """The default tag is the project's version; ``latest`` is opt-in."""
    match = IMAGE.match(_services()["web"]["image"])
    assert match is not None
    assert match["tag"] == _project_version()
    assert match["tag"] != "latest"


@pytest.mark.parametrize("service", APP_SERVICES)
def test_roles_wait_for_healthy_backing_services(service: str) -> None:
    """Application services start only once Postgres and Redis report healthy."""
    depends_on = _services()[service]["depends_on"]
    for backing in BACKING_SERVICES:
        assert depends_on[backing]["condition"] == "service_healthy"


@pytest.mark.parametrize("service", BACKING_SERVICES)
def test_backing_services_have_healthchecks(service: str) -> None:
    """Postgres and Redis define the healthchecks the roles wait on."""
    healthcheck = _services()[service]["healthcheck"]
    assert healthcheck["test"]
    assert not healthcheck.get("disable", False)


def test_web_keeps_the_image_healthcheck() -> None:
    """The web service inherits the image's ``/healthz`` check rather than replacing it."""
    assert "healthcheck" not in _services()["web"]


@pytest.mark.parametrize("service", ["worker", "scheduler"])
def test_non_web_roles_disable_the_http_healthcheck(service: str) -> None:
    """Worker and scheduler serve no HTTP, so the image's web check is turned off."""
    assert _services()[service]["healthcheck"] == {"disable": True}


@pytest.mark.parametrize("service", APP_SERVICES)
def test_roles_reach_backing_services_by_service_name(service: str) -> None:
    """The database and cache URLs point at the Compose services, not localhost."""
    environment = _services()[service]["environment"]
    assert "@postgres:5432/" in environment["DATABASE_URL"]
    assert environment["REDIS_URL"] == "redis://redis:6379/0"


@pytest.mark.parametrize("service", APP_SERVICES)
def test_roles_default_the_base_url_to_localhost(service: str) -> None:
    """Prod settings require APP_BASE_URL, so the stack supplies a local default."""
    environment = _services()[service]["environment"]
    assert environment["APP_BASE_URL"] == "${APP_BASE_URL:-http://localhost:8000}"
    assert "ALLOWED_HOSTS" not in environment


@pytest.mark.parametrize("service", APP_SERVICES)
def test_roles_share_the_app_data_volume(service: str) -> None:
    """Every role mounts the same named volume where generated keys live."""
    assert f"app-data:{DATA_DIR}" in _services()[service]["volumes"]


def test_data_lives_in_named_volumes() -> None:
    """Database, Redis, app data and backups each have a named volume."""
    compose = _load(COMPOSE)
    assert set(compose["volumes"]) == {
        "postgres-data",
        "redis-data",
        "app-data",
        "backups",
    }
    assert (
        "postgres-data:/var/lib/postgresql/data"
        in compose["services"]["postgres"]["volumes"]
    )
    assert "redis-data:/data" in compose["services"]["redis"]["volumes"]


def test_only_the_web_port_is_published() -> None:
    """Self-hosters expose port 8000 and nothing else, least of all Postgres."""
    services = _services()
    assert services["web"]["ports"] == ["${HTTP_PORT:-8000}:8000"]
    published = [name for name, service in services.items() if "ports" in service]
    assert published == ["web"]


def test_web_stop_grace_period_outlasts_gunicorn() -> None:
    """Docker waits longer than Gunicorn's graceful timeout before killing web."""
    grace = _seconds(_services()["web"]["stop_grace_period"])
    assert grace > config.gunicorn.graceful_timeout


def test_worker_stop_grace_period_lets_tasks_finish() -> None:
    """The worker gets minutes, not Docker's default 10 seconds, to finish a task."""
    grace = _default(_services()["worker"]["stop_grace_period"])
    assert _seconds(grace) >= 60


def test_dev_override_is_a_separate_project() -> None:
    """The dev stack never reuses a self-hosted stack's containers or volumes."""
    assert _load(COMPOSE_DEV)["name"] != _load(COMPOSE)["name"]


@pytest.mark.parametrize("service", APP_SERVICES)
def test_dev_override_builds_and_mounts_the_checkout(service: str) -> None:
    """In dev every role runs the local build on dev settings with the source mounted."""
    definition = _dev_services()[service]
    assert definition["build"] == {"context": ".", "args": {"DEV_GROUP": "devserver"}}
    assert definition["image"] == "cfb-poll-share:dev"
    assert definition["environment"]["DJANGO_SETTINGS_MODULE"] == "config.settings.dev"
    assert ".:/app" in definition["volumes"]


def test_dev_web_runs_runserver() -> None:
    """The dev web service uses Django's autoreloading server."""
    assert _dev_services()["web"]["command"] == "runserver"
    assert "runserver" in ROLES


def test_dev_frontend_watcher_rebuilds_the_bundle() -> None:
    """A Node service runs ``npm run dev`` against the mounted checkout."""
    frontend = _dev_services()["frontend"]
    assert frontend["image"].startswith("node:")
    assert "npm run dev" in " ".join(frontend["command"])
    assert ".:/src" in frontend["volumes"]


def test_dev_postgres_matches_the_test_suite_default() -> None:
    """The dev database is the one ``uv run pytest`` reaches by default, on loopback only."""
    dev = _dev_services()
    postgres = dev["postgres"]
    url = f"postgres://{postgres['environment']['POSTGRES_USER']}:"
    url += f"{postgres['environment']['POSTGRES_PASSWORD']}@localhost:5432/"
    url += postgres["environment"]["POSTGRES_DB"]
    default = next(var.default for var in env.variables if var.name == "DATABASE_URL")
    assert url == default
    assert postgres["ports"] == ["127.0.0.1:${DEV_POSTGRES_PORT:-5432}:5432"]
    for service in APP_SERVICES:
        assert dev[service]["environment"]["DATABASE_URL"] == (
            "postgres://postgres:postgres@postgres:5432/cfb"
        )
