"""Tests that the Dockerfile keeps the shape E2-01 set up.

These read the Dockerfile as text, so they run without Docker. The CI
``docker`` job builds the image and checks the result itself.
"""

import re
from pathlib import Path

import pytest
from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
DOCKERFILE = BASE_DIR / "Dockerfile"
DOCKERIGNORE = BASE_DIR / ".dockerignore"
STAGE_ORDER: tuple[str, ...] = ("frontend", "python", "runtime")
_FROM = re.compile(
    r"^FROM\s+(?:--platform=(?P<platform>\S+)\s+)?(?P<image>\S+)"
    r"(?:\s+AS\s+(?P<name>\S+))?$",
    re.IGNORECASE,
)


def _instructions() -> list[str]:
    """Return the Dockerfile's instructions, with continuations joined and comments dropped."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    joined = re.sub(r"\\\n\s*", " ", "\n".join(lines))
    return [line.strip() for line in joined.splitlines() if line.strip()]


def _stages() -> dict[str, tuple[str, list[str]]]:
    """Return each named stage as ``(base image, instructions)``, in file order."""
    stages: dict[str, tuple[str, list[str]]] = {}
    current: list[str] | None = None
    for line in _instructions():
        match = _FROM.match(line)
        if match:
            current = []
            stages[match["name"] or match["image"]] = (match["image"], current)
        elif current is not None:
            current.append(line)
    return stages


def _runtime() -> list[str]:
    """Return the instructions of the final ``runtime`` stage."""
    return _stages()["runtime"][1]


def _dockerignore_patterns() -> set[str]:
    """Return the patterns listed in ``.dockerignore``."""
    lines = DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def test_build_stages_are_frontend_python_runtime() -> None:
    """The image is built in the three stages the issue names, ending with runtime."""
    named = [name for name in _stages() if name in STAGE_ORDER]
    assert named == list(STAGE_ORDER)
    assert list(_stages())[-1] == "runtime"


def test_runtime_uses_slim_python_base() -> None:
    """The shipped stage starts from the slim Python image, not the build stages."""
    image, _ = _stages()["runtime"]
    assert image == "python:${PYTHON_VERSION}-slim"


def test_python_version_matches_the_project() -> None:
    """The image's Python is the version ``.python-version`` pins."""
    pinned = (BASE_DIR / ".python-version").read_text(encoding="utf-8").strip()
    assert f"ARG PYTHON_VERSION={pinned}" in _instructions()


def test_node_version_matches_nvmrc() -> None:
    """The frontend stage uses the Node major version CI uses."""
    pinned = (BASE_DIR / ".nvmrc").read_text(encoding="utf-8").strip()
    assert f"ARG NODE_VERSION={pinned}" in _instructions()


def test_frontend_installs_from_lockfile() -> None:
    """The frontend stage installs with ``npm ci`` and never ``npm install``."""
    runs = " ".join(_stages()["frontend"][1])
    assert "npm ci" in runs
    assert "npm install" not in runs
    assert "npm run build" in runs


def test_frontend_builds_on_the_build_platform() -> None:
    """The arch-independent bundle is built natively, never under emulation."""
    froms = [match for line in _instructions() if (match := _FROM.match(line))]
    frontend = next(match for match in froms if match["name"] == "frontend")
    assert frontend["platform"] == "$BUILDPLATFORM"


def test_python_installs_locked_runtime_dependencies() -> None:
    """The python stage installs exactly ``uv.lock``, without dev dependencies."""
    runs = [line for line in _stages()["python"][1] if line.startswith("RUN")]
    sync = next(line for line in runs if "uv sync" in line)
    assert "--frozen" in sync
    assert "--no-dev" in sync
    # The uv download cache is a build-time mount, so it never lands in a layer.
    assert "--mount=type=cache,target=/root/.cache/uv" in sync


def test_dev_group_is_empty_unless_a_build_asks_for_it() -> None:
    """The release image takes no extra dependency group by default."""
    assert 'ARG DEV_GROUP=""' in _instructions()
    sync = next(line for line in _stages()["python"][1] if "uv sync" in line)
    assert '${DEV_GROUP:+--group "${DEV_GROUP}"}' in sync


def test_runtime_copies_only_the_venv_and_bundle_from_build_stages() -> None:
    """Node, uv and caches stay behind: runtime takes just two built paths."""
    copies = [line for line in _runtime() if line.startswith("COPY --from=")]
    assert copies == [
        "COPY --from=python /opt/venv /opt/venv",
        "COPY --from=frontend /src/static/dist static/dist",
    ]


def test_runtime_collects_static_files_at_build_time() -> None:
    """``collectstatic`` runs while building, before the image drops root."""
    runtime = _runtime()
    collect = next(i for i, line in enumerate(runtime) if "collectstatic" in line)
    user = next(i for i, line in enumerate(runtime) if line.startswith("USER "))
    assert "--noinput" in runtime[collect]
    assert collect < user


def test_runtime_runs_as_non_root_user() -> None:
    """The last ``USER`` names an unprivileged account, not root."""
    users = [line.split()[1] for line in _runtime() if line.startswith("USER ")]
    assert users
    assert users[-1] not in {"root", "0", "0:0"}


def test_runtime_uses_prod_settings() -> None:
    """Containers load the production settings by default."""
    env = " ".join(line for line in _runtime() if line.startswith("ENV "))
    assert "DJANGO_SETTINGS_MODULE=config.settings.prod" in env


def test_healthcheck_calls_healthz() -> None:
    """Docker's health check asks the web role's ``/healthz`` endpoint."""
    checks = [line for line in _runtime() if line.startswith("HEALTHCHECK")]
    assert len(checks) == 1
    assert "/healthz" in checks[0]


def test_entrypoint_prepares_then_runs_web_by_default() -> None:
    """Every role starts through ``config.entrypoint``; with no command it is ``web``."""
    entrypoints = [line for line in _runtime() if line.startswith("ENTRYPOINT ")]
    cmd = [line for line in _runtime() if line.startswith("CMD ")]
    assert entrypoints == ['ENTRYPOINT ["python", "-m", "config.entrypoint"]']
    assert cmd == ['CMD ["web"]']


@pytest.mark.parametrize(
    "pattern", [".git", ".env", ".venv", "node_modules", "static/dist", "staticfiles"]
)
def test_dockerignore_excludes_local_state(pattern: str) -> None:
    """Secrets, environments and local build output never enter the build context."""
    assert pattern in _dockerignore_patterns()


def test_dockerignore_keeps_lockfiles() -> None:
    """The lockfiles the build installs from are part of the build context."""
    patterns = _dockerignore_patterns()
    for lockfile in ("uv.lock", "package-lock.json", "pyproject.toml", "package.json"):
        assert lockfile not in patterns
