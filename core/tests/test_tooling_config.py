"""Tests that lint, format and type-check settings stay as strict as E1-03 set them."""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)
# Hooks that must run on every commit.
REQUIRED_HOOKS: tuple[str, ...] = ("ruff", "ruff-format", "ty", "suppression-reason")


def _pyproject() -> dict[str, Any]:
    """Return the parsed ``pyproject.toml``."""
    with (BASE_DIR / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def _local_hooks() -> dict[str, dict[str, Any]]:
    """Return the ``repo: local`` pre-commit hooks, keyed by hook id."""
    config = yaml.safe_load((BASE_DIR / ".pre-commit-config.yaml").read_text())
    return {
        hook["id"]: hook
        for repo in config["repos"]
        if repo["repo"] == "local"
        for hook in repo["hooks"]
    }


def test_ruff_selects_docstring_and_annotation_rules() -> None:
    """Ruff applies pydocstyle, annotation and suppression-code rules."""
    selected = _pyproject()["tool"]["ruff"]["lint"]["select"]
    assert {"D", "ANN", "PGH"} <= set(selected)


def test_docstring_rules_are_not_waived_for_tests() -> None:
    """No per-file ignore switches off D or ANN rules for test modules."""
    per_file = _pyproject()["tool"]["ruff"]["lint"].get("per-file-ignores", {})
    waived = [
        pattern
        for pattern, codes in per_file.items()
        if "test" in pattern and any(code.startswith(("D", "ANN")) for code in codes)
    ]
    assert waived == []


def test_ty_treats_every_rule_as_an_error() -> None:
    """The ty check is strict: all rules are errors and warnings fail the check."""
    ty = _pyproject()["tool"]["ty"]
    assert ty["rules"] == {"all": "error"}
    assert ty["terminal"]["error-on-warning"] is True
    assert ty["analysis"]["respect-type-ignore-comments"] is False


@pytest.mark.parametrize("hook_id", REQUIRED_HOOKS)
def test_pre_commit_runs_required_hook(hook_id: str) -> None:
    """Each required check is a pre-commit hook that runs at commit time."""
    hook = _local_hooks()[hook_id]
    assert "pre-commit" in hook.get("stages", ["pre-commit"])


@pytest.mark.parametrize(
    ("line", "flagged"),
    [
        ("x = 1  # noqa: E501", True),
        ("x = 1  # ty: ignore[invalid-assignment]", True),
        ("x = 1  # type: ignore[assignment]", True),
        ("assert x  # nosec B101", True),
        ("x = 1  # noqa: E501  # URL cannot be split", False),
        ("x = 1  # ty: ignore[invalid-assignment]  # stub is too narrow", False),
        ("x = 1  # an ordinary comment", False),
    ],
)
def test_suppression_reason_hook_pattern(line: str, flagged: bool) -> None:
    """The hook flags a suppression only when it has no trailing reason comment."""
    pattern = re.compile(_local_hooks()["suppression-reason"]["entry"])
    assert (pattern.search(line) is not None) is flagged
