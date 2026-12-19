"""Tests for the coverage thresholds and the ``services/`` coverage gate."""

import tomllib
from pathlib import Path
from typing import Any

import pytest
from coverage import Coverage
from django.conf import settings

from core.tests.support.coverage_gate import services_coverage

BASE_DIR = Path(settings.BASE_DIR)
# A two-branch function; calling it with one argument covers 3 of its 4 lines.
SOURCE = "def f(x):\n    if x:\n        return 1\n    return 2\n"


def _pyproject() -> dict[str, Any]:
    """Return the parsed ``pyproject.toml``."""
    with (BASE_DIR / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def test_overall_coverage_threshold_is_93_and_counts_branches() -> None:
    """Coverage fails below 93% overall, branches included, and skips e2e."""
    coverage = _pyproject()["tool"]["coverage"]
    assert coverage["report"]["fail_under"] == 93
    assert coverage["run"]["branch"] is True
    assert "e2e/*" in coverage["run"]["omit"]


def test_services_coverage_threshold_is_90() -> None:
    """The ``services/`` gate fails below 90%."""
    ini = _pyproject()["tool"]["pytest"]["ini_options"]
    assert ini["services_cov_include"] == "*/services/*"
    assert float(ini["services_cov_fail_under"]) == 90


def test_pytest_blocks_network_by_default() -> None:
    """``addopts`` turns on pytest-socket for every run."""
    addopts = _pyproject()["tool"]["pytest"]["ini_options"]["addopts"].split()
    assert "--disable-socket" in addopts


def _measure(tmp_path: Path, argument: bool) -> Coverage:
    """Measure ``f(argument)`` from ``SOURCE`` written to ``tmp_path/app/services``."""
    services = tmp_path / "app" / "services"
    services.mkdir(parents=True)
    module = services / "sample.py"
    module.write_text(SOURCE, encoding="utf-8")
    cov = Coverage(data_file=None, config_file=False, include=[str(module)])
    cov.start()
    try:
        namespace: dict[str, object] = {}
        code = compile(SOURCE, str(module), "exec")
        exec(code, namespace)  # nosec B102  # runs the fixed SOURCE snippet
        function = namespace["f"]
        assert callable(function)
        function(argument)
    finally:
        cov.stop()
    return cov


def test_gate_reports_partial_coverage(tmp_path: Path) -> None:
    """Half-covered service code reports below 100%."""
    cov = _measure(tmp_path, argument=True)
    percent, report = services_coverage(cov, "*/services/*")
    assert percent == pytest.approx(75.0)
    assert "sample.py" in report


def test_gate_skips_when_no_service_matches(tmp_path: Path) -> None:
    """No matching files means nothing to gate."""
    cov = _measure(tmp_path, argument=False)
    assert services_coverage(cov, "*/no_such_dir/*") == (None, "")
