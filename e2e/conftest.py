"""Fixtures for the end-to-end suite.

The journey is one story told twice, once per viewport (see
``e2e/support/config.py``). Tests run in file order and leave what they made in
the ``world`` fixture, but a module that needs an admin, a friend, a ranking or
a model asks a fixture for it (``admin_ready``, ``member_page``, ``ranked``,
``modelled``), and the fixture makes it when no earlier test did. So a module
can run alone against a fresh stack; the whole folder is still the real run.
"""

import logging
import secrets
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest
from playwright.sync_api import Browser, BrowserContext, Page

from e2e.support.accounts import create_member, ensure_admin
from e2e.support.checks import ConsoleGuard
from e2e.support.config import CONFIG, VIEWPORTS, selected_viewports
from e2e.support.journey import build_ranking, make_model
from e2e.support.pages import sign_in
from e2e.support.stack import manage, seed_sample_players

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
    """Load the recorded sample season and its sample players once."""
    logger.info("Seeding the stack from recorded responses")
    manage("seed_dev_data", "--if-empty", "--no-community", "--no-efficiency")
    seed_sample_players()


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


@pytest.fixture(scope="session")
def admin_ready() -> None:
    """Make sure the stack has its admin (the first-run test claims it by hand)."""
    ensure_admin()


@pytest.fixture
def friend(world: World, admin_ready: None) -> Member:
    """The member account of this pass, created directly if signup did not.

    Needs the admin first: until one exists every page redirects to ``/setup/``.
    """
    if world.friend is None:
        username = f"friend-{world.label}"
        display_name = f"Friend {world.label}"
        world.friend = Member(
            username=username,
            password=create_member(username, display_name),
            display_name=display_name,
        )
    return world.friend


@pytest.fixture
def member_page(page: Page, friend: Member) -> Page:
    """The default page, signed in as the friend."""
    sign_in(page, friend.username, friend.password)
    return page


@pytest.fixture
def ranked(member_page: Page, world: World) -> None:
    """Make sure the friend has a ranking, building one if no earlier test did."""
    if world.ranking_slug is None:
        build_ranking(member_page, world)


@pytest.fixture
def modelled(ranked: None, member_page: Page, world: World) -> None:
    """Make sure the friend has a predictive model, making one if needed."""
    if world.model_slug is None:
        make_model(member_page, world)


@pytest.fixture(autouse=True)
def one_viewport_only(request: pytest.FixtureRequest) -> None:
    """Skip a ``one_viewport`` test everywhere but the first viewport pass.

    Permission checks, downloads and command-line checks look the same at any
    width, so they run once (on the desktop job in CI).
    """
    if request.node.get_closest_marker("one_viewport") is None:
        return
    if request.getfixturevalue("viewport_name") != next(iter(VIEWPORTS)):
        pytest.skip("not a visual check, run once on the first viewport pass")
