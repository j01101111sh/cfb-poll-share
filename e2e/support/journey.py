"""Steps of the journey that later tests build on, so a module can run alone.

``test_04`` and ``test_05`` are the tests of these flows; they call the same
functions. A module that only needs a ranking or a model to exist asks the
``ranked`` or ``modelled`` fixture, which runs the step if no earlier test did.
"""

import re
from typing import TYPE_CHECKING

from playwright.sync_api import Page, expect

from e2e.support.pages import builder_step, builder_template, visit

if TYPE_CHECKING:
    from e2e.conftest import World


def build_ranking(page: Page, world: World) -> None:
    """Start from a template, pick the sample season, preview and save.

    ``page`` must be signed in as the member. Records the ranking on ``world``.
    """
    visit(page, "/rankings/new/")
    builder_template(page, "Balanced efficiency")
    builder_step(page, "Basics")
    title = f"E2E ranking {world.label}"
    page.get_by_label("Title").fill(title)
    page.get_by_label("Season", exact=True).select_option("2025")
    builder_step(page, "Review")
    # The preview refreshes by itself after the form changes.
    expect(page.get_by_text("3 teams ranked")).to_be_visible()
    page.get_by_role("button", name="Save ranking").click()
    page.wait_for_load_state("networkidle")

    expect(page).to_have_url(re.compile(r"/r/[\w-]+/$"))
    expect(page.get_by_role("heading", level=1, name=title)).to_be_visible()
    expect(page.get_by_role("table")).to_be_visible()
    world.ranking_slug = page.url.rstrip("/").rsplit("/", 1)[-1]
    world.ranking_title = title


def make_model(page: Page, world: World) -> None:
    """Turn the world's ranking into a predictive model and land on its page."""
    visit(page, f"/rankings/{world.ranking_slug}/make-predictive/")
    page.get_by_label("Name").fill(f"E2E model {world.label}")
    page.get_by_role("button", name="Make predictive model").click()
    page.wait_for_load_state("networkidle")

    expect(page).to_have_url(re.compile(r"/models/[\w-]+/$"))
    expect(page.get_by_text("Not locked yet")).to_be_visible()
    world.model_slug = page.url.rstrip("/").rsplit("/", 1)[-1]
