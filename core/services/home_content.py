"""Content for the public home page.

The page copy lives here, not in the template, so tests can check it and later
issues can link each feature to its real page by setting ``url_name``.
"""

import logging
from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Feature:
    """One product area shown as a card on the home page.

    Attributes:
        slug: Stable identifier, used for the card's anchor id.
        title: Short heading.
        summary: One-sentence description.
        points: Two or three supporting details.
        url_name: URL name of the section's page, or ``None`` until it exists.
    """

    slug: str
    title: str
    summary: str
    points: tuple[str, ...]
    url_name: str | None = None


@dataclass(frozen=True, slots=True)
class FeatureLink:
    """A feature paired with its resolved URL, ready for the template.

    Attributes:
        feature: The feature to show.
        url: The section's URL, or ``None`` when it is not built yet.
    """

    feature: Feature
    url: str | None


@dataclass(frozen=True, slots=True)
class Step:
    """One step of the "How it works" list.

    Attributes:
        title: Short heading.
        detail: One-sentence explanation.
    """

    title: str
    detail: str


# Shown in the page's meta description, for search results and link previews.
DESCRIPTION = (
    "Self-hosted college football stats: leaderboards, custom weighted rankings, "
    "and predictions that lock before kickoff and are graded against Vegas and the polls."
)

FEATURES: tuple[Feature, ...] = (
    Feature(
        slug="leaderboards",
        title="Stat leaderboards",
        summary="Sort and filter team and player stats for every FBS and FCS season.",
        points=(
            "Offense, defense, special teams and efficiency",
            "Minimum sample sizes keep small samples off the top",
            "Every view is a shareable link",
        ),
    ),
    Feature(
        slug="rankings",
        title="Custom rankings",
        summary="Weight the stats you trust and rank teams your way.",
        points=(
            "Z-scores or percentiles put stats on one scale",
            "Warnings when two stats count the same thing",
            "Compare your top 25 with the AP, Coaches and CFP polls",
        ),
    ),
    Feature(
        slug="predictions",
        title="Graded predictions",
        summary="Turn a ranking into a model and see how it does against Vegas.",
        points=(
            "Picks lock before kickoff, with no hindsight",
            "Locked models never change; edits start a new version",
            "Graded against the spread and the polls every week",
        ),
    ),
)

STEPS: tuple[Step, ...] = (
    Step(
        title="Sync",
        detail="Background jobs pull games, stats, lines and polls from "
        "CollegeFootballData into your own database.",
    ),
    Step(
        title="Build",
        detail="Pick stats and weights to make a ranking, then turn it into a model.",
    ),
    Step(
        title="Lock",
        detail="Each pick locks before kickoff with the line and poll ranks known then.",
    ),
    Step(
        title="Grade",
        detail="Finished games grade every pick, and the standings update on their own.",
    ),
)


def resolve_url(url_name: str | None) -> str | None:
    """Return the URL for ``url_name``, or ``None`` if it is unset or not routed.

    A feature can name its page before the page's URLconf lands; until then the
    card renders without a link instead of failing the whole home page.
    """
    if url_name is None:
        return None
    try:
        return reverse(url_name)
    except NoReverseMatch:
        logger.warning("Home page feature links to unknown URL name %r", url_name)
        return None


def feature_links(features: tuple[Feature, ...] = FEATURES) -> tuple[FeatureLink, ...]:
    """Pair each feature with its URL, in display order."""
    return tuple(FeatureLink(feature=f, url=resolve_url(f.url_name)) for f in features)
