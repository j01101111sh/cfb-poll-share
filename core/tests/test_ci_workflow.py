"""Tests that the CI workflow keeps the jobs and settings E1-05 set up."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
WORKFLOW = BASE_DIR / ".github" / "workflows" / "ci.yml"
# Status checks that branch protection requires on main (docs/ci.md).
REQUIRED_CHECKS: tuple[str, ...] = ("ruff", "ty", "pytest", "frontend", "pre-commit")
# Hooks with a dedicated job, so the pre-commit job must not run them twice.
HOOKS_WITH_OWN_JOB: tuple[str, ...] = ("ruff", "ruff-format", "ty")


def _workflow() -> dict[str, Any]:
    """Return the parsed CI workflow."""
    return yaml.safe_load(WORKFLOW.read_text())


def _jobs() -> dict[str, dict[str, Any]]:
    """Return the workflow's jobs, keyed by job id."""
    return _workflow()["jobs"]


def _run_commands(job: dict[str, Any]) -> list[str]:
    """Return the ``run`` command of every step in ``job``."""
    return [step["run"] for step in job["steps"] if "run" in step]


def _uses(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the steps of ``job`` that call an action."""
    return [step for step in job["steps"] if "uses" in step]


def _triggers() -> dict[str, Any]:
    """Return the workflow triggers.

    PyYAML reads the bare ``on`` key as the boolean ``True`` (YAML 1.1), so
    both spellings are accepted.
    """
    workflow = _workflow()
    return workflow.get("on", workflow.get(True))


def test_runs_on_pull_requests_and_main() -> None:
    """Every pull request and every push to main is checked."""
    triggers = _triggers()
    assert "pull_request" in triggers
    assert triggers["push"]["branches"] == ["main"]


@pytest.mark.parametrize("check", REQUIRED_CHECKS)
def test_required_check_is_a_job_name(check: str) -> None:
    """Each documented required check is the display name of exactly one job."""
    names = [job.get("name", job_id) for job_id, job in _jobs().items()]
    assert names.count(check) == 1


def test_required_checks_are_documented() -> None:
    """``docs/ci.md`` lists every required check for branch protection."""
    doc = (BASE_DIR / "docs" / "ci.md").read_text()
    for check in REQUIRED_CHECKS:
        assert f"`{check}`" in doc


def test_superseded_pull_request_runs_are_cancelled() -> None:
    """A newer push to a PR cancels the older run, but runs on main finish."""
    concurrency = _workflow()["concurrency"]
    assert "github.ref" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == (
        "${{ github.event_name == 'pull_request' }}"
    )


def test_every_job_has_a_timeout() -> None:
    """A hung job fails instead of running for the six-hour default."""
    for job in _jobs().values():
        assert 0 < job["timeout-minutes"] <= 15


def test_ruff_job_checks_lint_and_format() -> None:
    """The ruff job runs the linter and the format check over the whole repo."""
    commands = _run_commands(_jobs()["ruff"])
    assert any(cmd.startswith("uv run ruff check") for cmd in commands)
    assert any(cmd.startswith("uv run ruff format --check") for cmd in commands)


def test_ty_job_runs_strict_type_check() -> None:
    """The ty job runs ``ty check``; strictness comes from ``pyproject.toml``."""
    assert any(
        cmd.startswith("uv run ty check") for cmd in _run_commands(_jobs()["ty"])
    )


def test_pytest_job_has_postgres_and_redis() -> None:
    """The test job runs against PostgreSQL and Redis service containers."""
    job = _jobs()["pytest"]
    images = {service["image"].split(":")[0] for service in job["services"].values()}
    assert {"postgres", "redis"} <= images
    assert job["env"]["DATABASE_URL"].startswith("postgres://")
    assert job["env"]["REDIS_URL"].startswith("redis://")


def test_pytest_job_runs_django_checks_and_tests() -> None:
    """The test job runs the system check, migration check and pytest."""
    commands = _run_commands(_jobs()["pytest"])
    assert "uv run python manage.py makemigrations --check --dry-run" in commands
    assert any(cmd.startswith("uv run python manage.py check") for cmd in commands)
    assert "uv run pytest" in commands


def test_frontend_job_type_checks_and_builds() -> None:
    """The frontend job type-checks and builds the bundle with a cached npm."""
    job = _jobs()["frontend"]
    assert _run_commands(job) == ["npm ci", "npm run typecheck", "npm run build"]
    node = next(s for s in _uses(job) if s["uses"].startswith("actions/setup-node"))
    assert node["with"]["cache"] == "npm"


def test_python_jobs_use_locked_cached_uv() -> None:
    """Every job that installs Python packages uses the uv cache and the lockfile."""
    for job_id, job in _jobs().items():
        uv_steps = [s for s in _uses(job) if s["uses"].startswith("astral-sh/setup-uv")]
        if not uv_steps:
            continue
        assert uv_steps[0]["with"]["enable-cache"] is True, job_id
        assert "uv sync --frozen" in _run_commands(job), job_id


def test_pre_commit_job_skips_hooks_with_own_job() -> None:
    """The pre-commit job does not repeat the ruff and ty jobs."""
    step = next(
        s
        for s in _jobs()["pre-commit"]["steps"]
        if "pre-commit run" in s.get("run", "")
    )
    assert "--all-files" in step["run"]
    skipped = set(step["env"]["SKIP"].split(","))
    assert set(HOOKS_WITH_OWN_JOB) <= skipped


def test_image_job_builds_once_with_a_layer_cache() -> None:
    """The image is built in one job, cached in the Actions cache and shared."""
    job = _jobs()["image"]
    build = next(s for s in _uses(job) if s["uses"].startswith("docker/build-push"))
    assert build["with"]["cache-from"].startswith("type=gha")
    assert build["with"]["cache-to"].startswith("type=gha")
    assert any(s["uses"].startswith("actions/upload-artifact") for s in _uses(job))
    for consumer in ("docker", "e2e-pass"):
        consumer_job = _jobs()[consumer]
        assert "image" in consumer_job["needs"]
        assert not any(
            cmd.startswith("docker build") for cmd in _run_commands(consumer_job)
        )
        assert any("docker load" in cmd for cmd in _run_commands(consumer_job))


def test_docker_job_checks_image_and_reports_size() -> None:
    """The docker job checks the image's contents and reports its size."""
    commands = _run_commands(_jobs()["docker"])
    report = next(cmd for cmd in commands if "docker export" in cmd)
    assert "$GITHUB_STEP_SUMMARY" in report
    check = next(cmd for cmd in commands if "command -v" in cmd)
    for tool in ("node", "uv", "gcc"):
        assert tool in check


def test_security_job_checks_deployment_and_audits_dependencies() -> None:
    """The security job runs ``check --deploy`` and both dependency audits."""
    job = _jobs()["security"]
    commands = "\n".join(_run_commands(job))
    assert "manage.py check --deploy --fail-level WARNING" in commands
    assert "pip-audit" in commands
    assert "--no-dev" in commands
    assert "npm audit --omit=dev" in commands


def test_security_job_deploy_check_uses_https_settings() -> None:
    """The deployment check runs on prod settings with every HTTPS option on."""
    step = next(
        s for s in _jobs()["security"]["steps"] if "check --deploy" in s.get("run", "")
    )
    env = step["env"]
    assert env["DJANGO_SETTINGS_MODULE"] == "config.settings.prod"
    assert env["APP_BASE_URL"].startswith("https://")
    for name in (
        "SECURE_HSTS_SECONDS",
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        "SECURE_HSTS_PRELOAD",
        "SECURE_SSL_REDIRECT",
    ):
        assert name in env


def test_dependabot_covers_every_ecosystem() -> None:
    """Dependabot opens update PRs for every ecosystem the project ships."""
    config = yaml.safe_load((BASE_DIR / ".github" / "dependabot.yml").read_text())
    ecosystems = {update["package-ecosystem"] for update in config["updates"]}
    assert ecosystems == {
        "uv",
        "npm",
        "github-actions",
        "docker",
        "devcontainers",
        "pre-commit",
    }


def test_codeql_workflow_scans_every_language_on_a_schedule() -> None:
    """CodeQL covers Python, JS/TS and Actions on PRs, main and weekly."""
    workflow = yaml.safe_load(
        (BASE_DIR / ".github" / "workflows" / "codeql.yml").read_text()
    )
    triggers = workflow.get("on", workflow.get(True))
    assert {"pull_request", "push", "schedule"} <= set(triggers)
    job = workflow["jobs"]["analyze"]
    assert set(job["strategy"]["matrix"]["language"]) == {
        "actions",
        "javascript-typescript",
        "python",
    }
    assert job["permissions"]["security-events"] == "write"
    assert 0 < job["timeout-minutes"] <= 15
    # CodeQL must not become a required check on main (docs/ci.md).
    assert "CodeQL" not in "".join(REQUIRED_CHECKS)


def test_e2e_job_runs_the_browser_tests_against_the_built_image() -> None:
    """The ``e2e-pass`` jobs run the script that drives the suite on the shared image."""
    job = _jobs()["e2e-pass"]
    commands = _run_commands(job)
    assert ".github/scripts/e2e-test-image.sh" in "\n".join(commands)
    script = BASE_DIR / ".github" / "scripts" / "e2e-test-image.sh"
    assert script.is_file()
    assert (BASE_DIR / ".github" / "e2e" / "compose.override.yaml").is_file()
    assert "e2e/pytest.ini" in script.read_text()


def test_e2e_runs_one_job_per_viewport_and_a_stable_gathering_check() -> None:
    """Passes (viewport x shard) run in parallel; ``e2e`` gathers them under one name."""
    jobs = _jobs()
    matrix = jobs["e2e-pass"]["strategy"]["matrix"]["viewport"]
    assert matrix == ["desktop-1280", "phone-360"]
    run = next(
        s for s in jobs["e2e-pass"]["steps"] if s.get("name") == "Run the browser tests"
    )
    assert run["env"]["E2E_VIEWPORTS"] == "${{ matrix.viewport }}"
    # Each viewport is also split into shards so no job nears its time limit.
    shards = jobs["e2e-pass"]["strategy"]["matrix"]["shard"]
    assert shards == [1, 2, 3]
    assert run["env"]["E2E_SHARD"] == "${{ matrix.shard }}/" + str(len(shards))
    gather = jobs["e2e"]
    assert gather["name"] == "e2e"
    assert gather["if"] == "always()"
    assert set(gather["needs"]) == {"changes", "e2e-pass"}


def test_unit_test_run_leaves_the_browser_tests_alone() -> None:
    """``uv run pytest`` ignores ``e2e/``, which needs a running stack and a browser."""
    pyproject = (BASE_DIR / "pyproject.toml").read_text()
    assert "--ignore=e2e" in pyproject


def test_e2e_job_caches_the_playwright_browser() -> None:
    """The browser download is cached on the lockfile, so only libraries reinstall."""
    job = _jobs()["e2e-pass"]
    cache = next(s for s in _uses(job) if s["uses"].startswith("actions/cache"))
    assert cache["with"]["path"] == "~/.cache/ms-playwright"
    assert "uv.lock" in cache["with"]["key"]
    assert any("playwright install-deps" in cmd for cmd in _run_commands(job))


def test_heavy_jobs_skip_documentation_only_changes_at_job_level() -> None:
    """Image, docker, e2e and backup skip via ``if``; required checks never do."""
    jobs = _jobs()
    # A workflow-level paths filter would leave required checks pending.
    assert "paths" not in (_triggers()["pull_request"] or {})
    for job_id in ("image", "docker", "e2e-pass", "backup"):
        assert jobs[job_id]["if"] == "needs.changes.outputs.app == 'true'", job_id
    for check in REQUIRED_CHECKS:
        assert "if" not in jobs[check], check
    assert "if" not in jobs["security"]


def _changed(*files: str, event: str = "pull_request") -> str:
    """Run ``changed-paths.sh`` on a throwaway repository and return its output."""
    import subprocess  # nosec B404  # runs git and a repo script in a temp repo
    import tempfile

    script = BASE_DIR / ".github" / "scripts" / "changed-paths.sh"

    def git(cwd: str, *args: str) -> str:
        """Run git in ``cwd`` and return stdout."""
        return subprocess.run(  # nosec B603 B607  # fixed git arguments
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    with tempfile.TemporaryDirectory() as repo:
        git(repo, "init", "-q")
        (Path(repo) / "seed.txt").write_text("x")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        base = git(repo, "rev-parse", "HEAD")
        for name in files:
            target = Path(repo) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("y")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "change")
        head = git(repo, "rev-parse", "HEAD")
        return subprocess.run(  # nosec B603  # the repo's own script
            [str(script), event, base, head],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()


@pytest.mark.parametrize(
    "files",
    [
        ("README.md",),
        ("docs/a/b.rst", "CHANGELOG.md"),
        (".github/ISSUE_TEMPLATE/x.yml",),
    ],
)
def test_changed_paths_skips_documentation_only(files: tuple[str, ...]) -> None:
    """Markdown, docs/ and issue templates alone leave the heavy jobs off."""
    assert _changed(*files) == "app=false"


@pytest.mark.parametrize(
    "files",
    [("README.md", "stats/x.py"), ("Dockerfile",), (".github/workflows/ci.yml",)],
)
def test_changed_paths_runs_for_anything_else(files: tuple[str, ...]) -> None:
    """Any non-documentation file turns the heavy jobs on."""
    assert _changed(*files) == "app=true"


def test_changed_paths_always_runs_on_push() -> None:
    """Pushes to main run every job, whatever changed."""
    assert _changed("README.md", event="push") == "app=true"
