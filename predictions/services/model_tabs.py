"""The tabs of a model's page: overview, picks, recipe, versions and activity."""

from enum import StrEnum
from urllib.parse import urlencode


class ModelTab(StrEnum):
    """The views of the model detail page."""

    OVERVIEW = "overview"
    PICKS = "picks"
    RECIPE = "recipe"
    VERSIONS = "versions"
    ACTIVITY = "activity"


TAB_LABELS: dict[ModelTab, str] = {
    ModelTab.OVERVIEW: "Overview",
    ModelTab.PICKS: "Picks",
    ModelTab.RECIPE: "Recipe",
    ModelTab.VERSIONS: "Versions",
    ModelTab.ACTIVITY: "Activity",
}


def parse_tab(value: str | None) -> ModelTab:
    """Return the tab named by ``value``; anything unknown means the overview."""
    try:
        return ModelTab(value)
    except ValueError:
        return ModelTab.OVERVIEW


def tab_links(season: str) -> tuple[tuple[str, str, str], ...]:
    """Return ``(value, label, href)`` per tab, keeping the season filter."""
    kept = {"season": season} if season else {}
    return tuple(
        (tab.value, TAB_LABELS[tab], f"?{urlencode({'tab': tab.value, **kept})}")
        for tab in ModelTab
    )
