"""Tests for the weight-sensitivity report (#597)."""

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig
from rankings.models.ranking_config import MissingPolicy, Normalization
from rankings.services.builder import build_preview, parse_rows
from rankings.services.compute import config_components
from rankings.services.scoring import ScoringComponent, ScoringOptions
from rankings.services.sensitivity import (
    Stability,
    analyse,
    classify,
    sensitivity_for,
)
from rankings.services.stat_checks import StatInfo
from rankings.tests.support_results import build_ranking

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

OPTIONS = ScoringOptions(
    normalization=Normalization.ZSCORE, missing_policy=MissingPolicy.EXCLUDE
)


def _components() -> list[ScoringComponent]:
    """Return two equally weighted, higher-is-better stats."""
    return [
        ScoringComponent("a", Decimal(1), True),
        ScoringComponent("b", Decimal(1), True),
    ]


def test_classify_thresholds() -> None:
    """One place is stable, three moderate, more is fragile."""
    assert classify(0) is Stability.STABLE
    assert classify(1) is Stability.STABLE
    assert classify(2) is Stability.MODERATE
    assert classify(3) is Stability.MODERATE
    assert classify(4) is Stability.FRAGILE


def test_a_clear_order_is_stable() -> None:
    """When one team wins on every stat, no nudge moves anyone."""
    matrix = {
        1: {"a": 30.0, "b": 30.0},
        2: {"a": 20.0, "b": 20.0},
        3: {"a": 10.0, "b": 10.0},
    }
    report = analyse(
        matrix,
        _components(),
        {"a": "A", "b": "B"},
        OPTIONS,
        2031,
        {1: "X", 2: "Y", 3: "Z"},
    )
    assert [t.label for t in report.teams] == [Stability.STABLE] * 3
    assert all(s.teams_moved == 0 for s in report.stats)
    assert report.summary == {"Stable": 3, "Moderate": 0, "Fragile": 0}


def test_close_teams_that_split_the_stats_flip() -> None:
    """Two teams that each win one stat swap when that stat's weight moves."""
    matrix = {
        1: {"a": 10.0, "b": 9.0},
        2: {"a": 9.0, "b": 10.05},
        3: {"a": 0.0, "b": 0.0},
    }
    report = analyse(
        matrix,
        _components(),
        {"a": "A", "b": "B"},
        OPTIONS,
        2031,
        {1: "X", 2: "Y", 3: "Z"},
    )
    by_team = {t.team: t for t in report.teams}
    assert by_team["X"].max_shift == 1
    assert by_team["X"].driver in {"A", "B"}
    assert by_team["Z"].max_shift == 0
    assert report.stats[0].teams_moved == 2
    assert report.nudge_percent == 25


def test_the_report_for_a_saved_recipe_reads_its_components() -> None:
    """The service builds the matrix itself and names the top teams."""
    fixture = build_ranking()
    info = {
        c.key: StatInfo(c.key, c.higher_is_better, c.key)
        for c in config_components(fixture.config)
    }
    report = sensitivity_for(fixture.config, config_components(fixture.config), info)
    assert report is not None
    assert [t.team for t in report.teams] == ["Alpha", "Bravo", "Charlie"]
    assert {s.key for s in report.stats} == set(info)


def test_a_nudge_changes_nothing_stored() -> None:
    """The report writes no rows and leaves the weights alone."""
    fixture = build_ranking()
    before = [(c.key, c.weight) for c in config_components(fixture.config)]
    sensitivity_for(fixture.config, config_components(fixture.config), {})
    assert RankingConfig.objects.count() == 1
    assert [(c.key, c.weight) for c in config_components(fixture.config)] == before


def test_the_builder_preview_includes_the_report() -> None:
    """An unsaved recipe is analysed in the preview."""
    fixture = build_ranking()
    rows = parse_rows(["team.pts_test", "team.allowed_test"], ["1", "2"])
    preview = build_preview(fixture.config, rows)
    assert preview.sensitivity is not None
    assert len(preview.sensitivity.stats) == 2


def _login(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def test_the_stability_page_is_open_to_members_not_anonymous() -> None:
    """Owner, another member and staff read it; anonymous visitors sign in."""
    fixture = build_ranking()
    url = reverse("rankings:stability", args=[fixture.config.slug])
    owner = fixture.config.owner
    for user in (owner, UserFactory.create(), UserFactory.create(is_staff=True)):
        response = _login(user).get(url)
        assert response.status_code == 200
        assert "How stable is this order?" in response.content.decode()
    assert Client().get(url).status_code == 302


def test_a_hidden_ranking_is_closed_to_other_members() -> None:
    """A ranking hidden by staff gives other members a 403."""
    fixture = build_ranking(hidden_by_staff=True)
    url = reverse("rankings:stability", args=[fixture.config.slug])
    assert _login(UserFactory.create()).get(url).status_code == 403
    assert _login(fixture.config.owner).get(url).status_code == 200


def test_a_ranking_with_no_weights_explains_why() -> None:
    """A hand-ordered ranking shows a note instead of a report."""
    fixture = build_ranking(mode="manual", week=1)
    url = reverse("rankings:stability", args=[fixture.config.slug])
    response = _login(fixture.config.owner).get(url)
    assert "weighted stats" in response.content.decode()


def test_the_detail_page_links_to_stability() -> None:
    """A weighted ranking's page offers the link."""
    fixture = build_ranking()
    response = _login(fixture.config.owner).get(
        reverse("rankings:detail", args=[fixture.config.slug]) + "?tab=tools"
    )
    assert (
        reverse("rankings:stability", args=[fixture.config.slug])
        in response.content.decode()
    )
