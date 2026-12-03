"""A pytest plugin that fails the run when ``services/`` coverage is too low.

``[tool.coverage.report] fail_under`` gates the whole project. Business logic
lives in ``services/`` and is held to a higher bar, which coverage.py cannot
express on its own. This plugin reads the data pytest-cov has just saved and
reports the ``services/`` packages separately.

Settings, in ``[tool.pytest.ini_options]``:

- ``services_cov_include``: glob of the files to gate (default ``*/services/*``).
- ``services_cov_fail_under``: minimum percentage (default ``90``).
"""

import io
import logging
from collections.abc import Generator

import pytest
from coverage import Coverage
from coverage.exceptions import NoDataError

logger = logging.getLogger(__name__)

DEFAULT_INCLUDE = "*/services/*"
DEFAULT_FAIL_UNDER = "90"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register the ini settings for the services coverage gate."""
    parser.addini(
        "services_cov_include",
        "Glob of files held to services_cov_fail_under.",
        default=DEFAULT_INCLUDE,
    )
    parser.addini(
        "services_cov_fail_under",
        "Minimum line coverage, in percent, for services_cov_include.",
        default=DEFAULT_FAIL_UNDER,
    )


def services_coverage(cov: Coverage, include: str) -> tuple[float | None, str]:
    """Return the coverage of files matching ``include`` and the text report.

    The percentage is ``None`` when no measured file matches ``include``, for
    example before any service exists or when only a few tests ran.
    """
    report = io.StringIO()
    try:
        percent = cov.report(include=[include], file=report, show_missing=True)
    except NoDataError:
        return None, ""
    return percent, report.getvalue()


def _coverage_is_on(config: pytest.Config) -> bool:
    """Return whether pytest-cov measured this run and this is the controller."""
    if hasattr(config, "workerinput"):
        # An xdist worker; the controller combines data and reports once.
        return False
    if config.getoption("no_cov", default=False):
        return False
    return bool(config.getoption("cov_source", default=None))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> Generator[None, object, object]:
    """Check ``services/`` coverage after pytest-cov has saved its data.

    ``tryfirst`` makes this wrapper the outer one, so pytest-cov's own wrapper
    has already combined and saved the data when this code resumes.
    """
    result = yield
    config = session.config
    if not _coverage_is_on(config) or config.getoption("collectonly"):
        return result

    include = str(config.getini("services_cov_include"))
    fail_under = float(str(config.getini("services_cov_fail_under")))
    cov = Coverage(config_file=str(config.rootpath / "pyproject.toml"))
    cov.load()
    percent, report = services_coverage(cov, include)

    reporter = config.pluginmanager.getplugin("terminalreporter")
    if percent is None:
        logger.info("No files match %s; skipping the services coverage gate.", include)
        return result
    message = (
        f"Services coverage ({include}): {percent:.2f}%, required {fail_under:.0f}%."
    )
    if percent < fail_under:
        if reporter is not None:
            reporter.write(f"\n{report}\nFAIL {message}\n", red=True, bold=True)
        session.testsfailed += 1
    elif reporter is not None:
        reporter.write(f"\n{message}\n", green=True)
    return result
