"""The tabs of a ranking's page: results, recipe, models and tools."""

from enum import StrEnum


class DetailTab(StrEnum):
    """The views of the ranking detail page."""

    RESULTS = "results"
    RECIPE = "recipe"
    MODELS = "models"
    TOOLS = "tools"


TAB_LABELS: dict[DetailTab, str] = {
    DetailTab.RESULTS: "Results",
    DetailTab.RECIPE: "Recipe",
    DetailTab.MODELS: "Models",
    DetailTab.TOOLS: "Tools",
}


def parse_tab(value: str | None, *, has_models: bool = False) -> DetailTab:
    """Return the tab named by ``value``; anything unknown means results.

    The models tab only exists when the viewer can see a model built from the
    ranking, so asking for it otherwise shows the results.
    """
    try:
        tab = DetailTab(value)
    except ValueError:
        return DetailTab.RESULTS
    if tab is DetailTab.MODELS and not has_models:
        return DetailTab.RESULTS
    return tab


def tab_choices(*, has_models: bool = False) -> tuple[tuple[str, str], ...]:
    """Return ``(value, label)`` for each tab, in display order."""
    return tuple(
        (tab.value, TAB_LABELS[tab])
        for tab in DetailTab
        if has_models or tab is not DetailTab.MODELS
    )
