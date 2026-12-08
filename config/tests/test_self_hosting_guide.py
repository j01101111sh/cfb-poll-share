"""Checks that docs/self-hosting.md only names things that exist.

The guide is for people who copy its commands, so a renamed service, profile,
variable or page must fail a test rather than a reader.
"""

import re
from pathlib import Path
from typing import Any

import yaml
from django.conf import settings
from django.core.management import get_commands

BASE_DIR = Path(settings.BASE_DIR)
GUIDE = BASE_DIR / "docs" / "self-hosting.md"
COMPOSE = BASE_DIR / "compose.yaml"
FENCE = re.compile(r"```(?:sh|bash)\n(.*?)```", re.DOTALL)
# Variables that Compose reads, so they live in docs/compose.md and
# docs/backup.md rather than in .env.example.
COMPOSE_ONLY_DOCS = ("docs/compose.md", "docs/backup.md")


def _shell_lines() -> list[str]:
    """Return every non-blank line of the guide's shell code blocks."""
    text = GUIDE.read_text(encoding="utf-8")
    lines = [ln for block in FENCE.findall(text) for ln in block.splitlines()]
    return [ln.strip() for ln in lines if ln.strip()]


def _compose_commands() -> list[str]:
    """Return the guide's `docker compose` command lines."""
    return [ln for ln in _shell_lines() if ln.startswith("docker compose")]


def test_guide_compose_commands_name_real_services_and_profiles() -> None:
    """Services after `exec`/`run`, and `--profile` names, exist in compose.yaml."""
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services: dict[str, Any] = compose["services"]
    profiles = {p for svc in services.values() for p in svc.get("profiles", [])}
    commands = _compose_commands()
    assert commands, "the guide shows no docker compose commands"
    for line in commands:
        for profile in re.findall(r"--profile (\S+)", line):
            assert profile in profiles, line
        match = re.search(r"\b(?:exec|run(?: --rm)?) (\S+)", line)
        if match:
            assert match.group(1) in services, line


def test_guide_env_variables_are_documented() -> None:
    """Each `NAME=value` the guide sets is in .env.example or the Compose docs."""
    known = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    for doc in COMPOSE_ONLY_DOCS:
        known += (BASE_DIR / doc).read_text(encoding="utf-8")
    text = GUIDE.read_text(encoding="utf-8")
    names = set(re.findall(r"\b([A-Z][A-Z0-9_]{3,})=", text))
    names.discard("EOF")
    assert {"APP_BASE_URL", "IMAGE_TAG", "REGISTRATION_MODE"} <= names
    for name in names:
        assert name in known, f"{name} is not documented outside the guide"


def test_guide_manage_commands_exist() -> None:
    """Every `manage.py <command>` in the guide is a registered command."""
    text = GUIDE.read_text(encoding="utf-8")
    commands = re.findall(r"manage\.py (\w+)", text)
    assert commands
    for command in commands:
        assert command in get_commands(), command


def test_guide_relative_links_resolve() -> None:
    """Links to other files in the repository point at files that exist."""
    text = GUIDE.read_text(encoding="utf-8")
    for target in re.findall(r"\]\((?!https?:)([^)#]+)(?:#[^)]*)?\)", text):
        assert (GUIDE.parent / target).resolve().exists(), target


def test_guide_app_urls_are_routed() -> None:
    """The in-app paths the guide sends people to resolve."""
    from django.urls import resolve

    for path in ("/setup/", "/accounts/invites/", "/accounts/signup/", "/ops/"):
        assert resolve(path)
