"""Fixtures for the end-to-end suite.

The journey is one story told twice, once per viewport (see
``e2e/support/config.py``). Tests run in file order and hand state to each
other through the ``world`` fixture, so run the whole folder, not one test.
"""

import logging
import secrets
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest
from playwright.sync_api import Browser, BrowserContext, Page

from e2e.support.checks import ConsoleGuard
from e2e.support.config import CONFIG, VIEWPORTS, selected_viewports
from e2e.support.pages import sign_in
from e2e.support.stack import manage

logger = logging.getLogger(__name__)


@dataclass
class Member:
    """An account the journey created."""

    username: str
    password: str
    display_name: str


@dataclass
class World:
    """What earlier tests in this pass created, for later tests to use."""

    label: str
    friend: Member | None = None
    invite_url: str | None = None
    ranking_slug: str | None = None
    ranking_title: str | None = None
    model_slug: str | None = None
    notes: dict[str, Any] = field(default_factory=dict)


@pytest.fixture(
    scope="session", params=list(selected_viewports()), ids=list(selected_viewports())
)
def viewport_name(request: pytest.FixtureRequest) -> str:
    """Name of the viewport this pass of the journey uses."""
    return str(request.param)


@pytest.fixture(scope="session")
def browser_context_args(
    browser_context_args: dict[str, Any], viewport_name: str
) -> dict[str, Any]:
    """Open every context at the pass's viewport, against the stack's base URL."""
    return {
        **browser_context_args,
        "viewport": VIEWPORTS[viewport_name],
        "base_url": CONFIG.base_url,
        "has_touch": viewport_name.startswith("phone"),
        "is_mobile": viewport_name.startswith("phone"),
    }


@pytest.fixture(scope="session")
def browser_type_launch_args(
    browser_type_launch_args: dict[str, Any],
) -> dict[str, Any]:
    """Use ``E2E_CHROMIUM_PATH`` when set, and let a container sandbox launch."""
    args = {**browser_type_launch_args, "args": ["--no-sandbox"]}
    if CONFIG.chromium_path is not None:
        args["executable_path"] = CONFIG.chromium_path
    return args


@pytest.fixture(scope="session")
def world(viewport_name: str) -> World:
    """Shared state for one pass of the journey."""
    return World(label=viewport_name.replace("-", "") + "-" + secrets.token_hex(3))


@pytest.fixture(scope="session", autouse=True)
def seeded_stack() -> None:
    """Load the recorded sample season once, so pages have data to show."""
    logger.info("Seeding the stack from recorded responses")
    manage("seed_dev_data", "--if-empty")


@pytest.fixture(autouse=True)
def console_guard(
    request: pytest.FixtureRequest, context: BrowserContext
) -> Generator[ConsoleGuard]:
    """Fail the test on any console error, uncaught error or CSP violation.

    A test that expects one marks itself with
    ``@pytest.mark.allow_console("fragment")``.
    """
    guard = ConsoleGuard()
    for marker in request.node.iter_markers("allow_console"):
        guard.allowed.extend(marker.args)
    guard.attach(context)
    yield guard
    assert not guard.problems, "Browser problems:\n" + "\n".join(guard.problems)


@pytest.fixture
def new_visitor(
    browser: Browser, browser_context_args: dict[str, Any]
) -> Generator[Callable[..., Page]]:
    """Return a factory for pages in separate, signed-out browser contexts.

    Every context gets the same console and CSP watching as the default page,
    and the test fails at the end if any of them saw a problem.
    """
    guards: list[ConsoleGuard] = []
    contexts: list[BrowserContext] = []

    def make(color_scheme: Literal["light", "dark"] | None = None) -> Page:
        """Open a new context and return its first page.

        ``color_scheme`` sets the browser's preferred colour scheme; the default
        leaves it to the browser (light).
        """
        options = dict(browser_context_args)
        if color_scheme is not None:
            options["color_scheme"] = color_scheme
        context = browser.new_context(**options)
        guard = ConsoleGuard()
        guard.attach(context)
        contexts.append(context)
        guards.append(guard)
        return context.new_page()

    yield make
    for context in contexts:
        context.close()
    problems = [problem for guard in guards for problem in guard.problems]
    assert not problems, "Browser problems:\n" + "\n".join(problems)


@pytest.fixture
def member_page(page: Page, world: World) -> Page:
    """The default page, signed in as the friend who signed up earlier."""
    assert world.friend, "the signup test runs first"
    sign_in(page, world.friend.username, world.friend.password)
    return page
