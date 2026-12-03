"""Tests that the image publishing workflow keeps the shape E2-05 set up."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings

from config.env import env
from config.secret_keys import PERSISTED_KEYS

BASE_DIR = Path(settings.BASE_DIR)
WORKFLOW = BASE_DIR / ".github" / "workflows" / "publish.yml"
SMOKE_TEST = BASE_DIR / ".github" / "scripts" / "smoke-test-image.sh"
# Tag rules the issue asks for: SemVer, latest on releases, edge on main, SHA.
EXPECTED_TAG_RULES: tuple[str, ...] = (
    "type=semver,pattern={{version}}",
    "type=semver,pattern={{major}}.{{minor}}",
    "type=semver,pattern={{major}},",
    "type=raw,value=latest,",
    "type=edge,branch=main",
    "type=sha,",
)


def _workflow() -> dict[str, Any]:
    """Return the parsed publishing workflow."""
    return yaml.safe_load(WORKFLOW.read_text())


def _jobs() -> dict[str, dict[str, Any]]:
    """Return the workflow's jobs, keyed by job id."""
    return _workflow()["jobs"]


def _triggers() -> dict[str, Any]:
    """Return the workflow triggers.

    PyYAML reads the bare ``on`` key as the boolean ``True`` (YAML 1.1), so
    both spellings are accepted.
    """
    workflow = _workflow()
    return workflow.get("on", workflow.get(True))


def _step(job: dict[str, Any], uses: str) -> dict[str, Any]:
    """Return the first step of ``job`` that calls the action ``uses``."""
    return next(s for s in job["steps"] if s.get("uses", "").startswith(uses))


def _meta(job_id: str) -> dict[str, Any]:
    """Return the inputs of the metadata-action step in ``job_id``."""
    return _step(_jobs()[job_id], "docker/metadata-action")["with"]


def test_publishes_from_main_and_version_tags() -> None:
    """Pushes to main and ``v*.*.*`` tags publish; pull requests only build."""
    triggers = _triggers()
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["push"]["tags"] == ["v*.*.*"]
    assert "Dockerfile" in triggers["pull_request"]["paths"]


def test_publishing_runs_are_never_cancelled() -> None:
    """Only superseded pull request runs are cancelled, never a publish."""
    assert _workflow()["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name == 'pull_request' }}"
    )


def test_builds_amd64_and_arm64_on_native_runners() -> None:
    """Each platform builds on a runner of its own architecture, without QEMU."""
    matrix = _jobs()["build"]["strategy"]["matrix"]["include"]
    runners = {entry["platform"]: entry["runner"] for entry in matrix}
    assert runners == {
        "linux/amd64": "ubuntu-24.04",
        "linux/arm64": "ubuntu-24.04-arm",
    }
    steps = _jobs()["build"]["steps"]
    assert not any("setup-qemu" in s.get("uses", "") for s in steps)


def test_build_pushes_by_digest_with_attestations_and_cache() -> None:
    """Platform images are pushed by digest with SBOM, provenance and layer cache."""
    build = _step(_jobs()["build"], "docker/build-push-action")["with"]
    assert "push-by-digest=true" in build["outputs"]
    assert build["platforms"] == "${{ matrix.platform }}"
    assert "mode=max" in build["provenance"]
    assert build["sbom"] == "${{ github.event_name != 'pull_request' }}"
    assert build["cache-from"].startswith("type=gha,scope=")
    assert build["cache-to"].startswith(build["cache-from"])
    assert "mode=max" in build["cache-to"]


def test_pull_requests_push_nothing() -> None:
    """The registry login and the publish job are skipped on pull requests."""
    login = _step(_jobs()["build"], "docker/login-action")
    assert login["if"] == "github.event_name != 'pull_request'"
    assert _jobs()["publish"]["if"] == "github.event_name != 'pull_request'"


def test_publish_joins_digests_into_one_manifest_list() -> None:
    """The publish job waits for both builds and creates one tagged list."""
    publish = _jobs()["publish"]
    assert publish["needs"] == "build"
    commands = " ".join(s.get("run", "") for s in publish["steps"])
    assert "docker buildx imagetools create" in commands


@pytest.mark.parametrize("job_id", ["build", "publish"])
def test_only_image_jobs_can_write_packages(job_id: str) -> None:
    """The workflow defaults to read-only; the image jobs add package writes."""
    assert _workflow()["permissions"] == {"contents": "read"}
    assert _jobs()[job_id]["permissions"] == {"contents": "read", "packages": "write"}


@pytest.mark.parametrize("rule", EXPECTED_TAG_RULES)
def test_tag_rules(rule: str) -> None:
    """The manifest list gets SemVer, latest, edge and commit tags."""
    assert rule in _meta("publish")["tags"]


def test_bare_major_and_latest_skip_pre_1_0_and_pre_releases() -> None:
    """``0`` is never a tag, and ``latest`` never points at a pre-release."""
    tags = _meta("publish")["tags"].splitlines()
    major = next(t for t in tags if "pattern={{major}}," in t)
    assert "refs/tags/v0." in major
    latest = next(t for t in tags if "value=latest" in t)
    assert "!contains(github.ref_name, '-')" in latest
    assert _meta("publish")["flavor"] == "latest=false"


def test_build_and_publish_metadata_agree() -> None:
    """The version label inside each image matches the tags on the list."""
    assert _meta("build") == _meta("publish")


def test_oci_license_label_matches_the_license_file() -> None:
    """The image declares the licence the repository ships under."""
    assert (BASE_DIR / "LICENSE").read_text().startswith("MIT License")
    assert "org.opencontainers.image.licenses=MIT" in _meta("publish")["labels"]


def test_each_platform_image_is_started_after_the_build() -> None:
    """Both architectures run the smoke test against the image they built."""
    runs = [s.get("run", "") for s in _jobs()["build"]["steps"]]
    assert any(r.startswith(".github/scripts/smoke-test-image.sh") for r in runs)
    assert any(r.startswith("docker pull") for r in runs)


def test_smoke_test_checks_architecture_and_healthz() -> None:
    """The smoke test is executable and checks the arch and ``/healthz``."""
    assert SMOKE_TEST.stat().st_mode & 0o111
    script = SMOKE_TEST.read_text()
    assert script.startswith("#!/usr/bin/env bash")
    assert "{{.Architecture}}" in script
    assert "/healthz" in script


def test_smoke_test_sets_every_required_prod_variable() -> None:
    """The smoke test passes each variable prod settings refuse to start without.

    Keys the entrypoint generates into ``/data`` on first start are left out.
    Regression test: E3-01 made ``APP_BASE_URL`` required and the first
    publish run on main failed because the script did not set it.
    """
    generated = {key.env_name for key in PERSISTED_KEYS}
    required = {var.name for var in env.variables if var.required_in_prod}
    script = SMOKE_TEST.read_text()
    for name in sorted(required - generated):
        assert f"--env {name}=" in script, name


def test_every_job_has_a_timeout() -> None:
    """A hung job fails instead of running for the six-hour default."""
    for job in _jobs().values():
        assert 0 < job["timeout-minutes"] <= 30
