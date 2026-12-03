"""Tests for the home page content service."""

import logging

import pytest

from core.services.home_content import (
    FEATURES,
    STEPS,
    Feature,
    feature_links,
    resolve_url,
)


def make_feature(url_name: str | None) -> Feature:
    """Return a minimal feature that links to ``url_name``."""
    return Feature(slug="x", title="X", summary="X.", points=("x",), url_name=url_name)


def test_feature_slugs_are_unique() -> None:
    """Slugs become element ids, so they must not repeat."""
    slugs = [f.slug for f in FEATURES]
    assert len(slugs) == len(set(slugs))


def test_home_covers_the_three_product_areas() -> None:
    """The page presents leaderboards, rankings and predictions, in that order."""
    assert [f.slug for f in FEATURES] == ["leaderboards", "rankings", "predictions"]


def test_steps_are_present() -> None:
    """Each step of "How it works" has a title and a detail."""
    assert STEPS
    assert all(step.title and step.detail for step in STEPS)


def test_resolve_url_none_means_no_link() -> None:
    """A feature without a URL name renders without a link."""
    assert resolve_url(None) is None


def test_resolve_url_reverses_known_name() -> None:
    """A routed URL name resolves to its path."""
    assert resolve_url("core:home") == "/"


def test_resolve_url_unknown_name_logs_and_returns_none(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unrouted URL name falls back to no link and logs a warning."""
    with caplog.at_level(logging.WARNING, logger="core.services.home_content"):
        assert resolve_url("stats:missing") is None
    assert "stats:missing" in caplog.text


def test_feature_links_pairs_features_with_urls() -> None:
    """``feature_links`` keeps order and resolves each URL."""
    linked, unlinked = make_feature("core:home"), make_feature(None)
    result = feature_links((linked, unlinked))
    assert [(r.feature, r.url) for r in result] == [(linked, "/"), (unlinked, None)]
