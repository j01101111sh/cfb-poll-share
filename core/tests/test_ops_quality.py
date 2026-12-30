"""Tests for the staff-only data quality drill-down page."""

from datetime import UTC, datetime

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services.ops_quality import PAGE_SIZE, build_check_detail
from core.tests.support.layout import squash
from stats.models import DataQualityFinding, SyncRun
from stats.tests.factories import (
    DataQualityFindingFactory,
    GameFactory,
    SyncRunFactory,
)

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
CHECK = DataQualityFinding.Check.COMPLETED_WITHOUT_SCORE
URL = f"/ops/quality/{CHECK}/"


def _staff(client: Client) -> Client:
    """Sign ``client`` in as staff and return it."""
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _checked_run(**summary: int):  # noqa: ANN202  # return type is the SyncRun model
    """Create a run that the checks covered."""
    return SyncRunFactory.create(quality_checked_at=NOW, quality_summary=summary)


@pytest.mark.usefixtures("recorded_manifest")
def test_staff_sees_every_finding_with_game_link(client: Client) -> None:
    """The page lists the findings, links the game and shows the full count."""
    game = GameFactory.create(completed=True)
    run = _checked_run(**{CHECK: 3})
    DataQualityFindingFactory.create(
        sync_run=run, subject=f"Game {game.cfbd_id}", message="No score."
    )
    DataQualityFindingFactory.create_batch(2, sync_run=run)
    html = squash(_staff(client).get(URL).content.decode())
    assert "3 issues found" in html
    assert f"Game {game.cfbd_id}" in html
    assert f"/games/{game.pk}/" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_capped_findings_say_so(client: Client) -> None:
    """A summary count above the stored rows is called out."""
    run = _checked_run(**{CHECK: 500})
    DataQualityFindingFactory.create(sync_run=run)
    html = squash(_staff(client).get(URL).content.decode())
    assert "Only the first 1 are stored" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_stat_findings_show_value_and_range(client: Client) -> None:
    """An out-of-range stat shows its value and the allowed range."""
    check = DataQualityFinding.Check.STAT_OUT_OF_RANGE
    run = _checked_run(**{check: 1})
    DataQualityFindingFactory.create(
        sync_run=run,
        kind=check,
        subject="team.made_up_ppa for Ohio State 2026",
        message="Value 12 is outside the plausible range for unit ppa.",
    )
    html = squash(_staff(client).get(f"/ops/quality/{check}/").content.decode())
    assert "allowed -5 to 5 (ppa)" in html


@pytest.mark.parametrize(
    ("key", "unit", "allowed"),
    [
        ("team.sp_rating", "points", "-100 to 100 (points)"),
        ("team.off_total_ppa", "ppa", "-2000 to 2000 (ppa)"),
        ("team.made_up_ppa", "ppa", "-5 to 5 (ppa)"),
    ],
)
def test_allowed_range_matches_the_check(key: str, unit: str, allowed: str) -> None:
    """A key override sets the shown range; a unit-only stat uses the unit's."""
    check = DataQualityFinding.Check.STAT_OUT_OF_RANGE
    run = _checked_run(**{check: 1})
    DataQualityFindingFactory.create(
        sync_run=run,
        kind=check,
        subject=f"{key} for Ohio State 2026",
        message=f"Value 9999 is outside the plausible range for unit {unit}.",
    )
    row = build_check_detail(check, run, 1).rows[0]
    assert row.allowed == allowed


def test_findings_are_paginated() -> None:
    """Only one page of findings is built at a time."""
    run = _checked_run(**{CHECK: PAGE_SIZE + 1})
    DataQualityFindingFactory.create_batch(PAGE_SIZE + 1, sync_run=run)
    assert len(build_check_detail(CHECK, run, 1).rows) == PAGE_SIZE
    assert len(build_check_detail(CHECK, run, 2).rows) == 1


@pytest.mark.usefixtures("recorded_manifest")
def test_run_can_be_chosen(client: Client) -> None:
    """``?run=`` shows an older run; an unchecked run is a 404."""
    old = _checked_run(**{CHECK: 1})
    DataQualityFindingFactory.create(sync_run=old, subject="Game 111")
    _checked_run(**{CHECK: 0})
    client = _staff(client)
    assert "Game 111" in client.get(f"{URL}?run={old.pk}").content.decode()
    unchecked = SyncRunFactory.create()
    assert client.get(f"{URL}?run={unchecked.pk}").status_code == 404


def test_unknown_check_and_no_runs_are_404(client: Client) -> None:
    """A made-up check, or no checked run, gives a 404."""
    client = _staff(client)
    _checked_run()
    assert client.get("/ops/quality/nonsense/").status_code == 404
    SyncRun.objects.all().delete()
    assert client.get(URL).status_code == 404


@pytest.mark.usefixtures("recorded_manifest")
def test_dashboard_links_to_checks_with_findings(client: Client) -> None:
    """Checks with findings link to their page; clean ones do not."""
    _checked_run(**{CHECK: 1, DataQualityFinding.Check.DUPLICATE_GAME: 0})
    html = _staff(client).get("/ops/").content.decode()
    assert f'href="{URL}"' in html
    assert "/ops/quality/duplicate_game/" not in html


@pytest.mark.parametrize("who", ["anonymous", "other"])
def test_non_staff_get_404(client: Client, who: str) -> None:
    """Anonymous visitors go to login and ordinary users cannot see the page."""
    _checked_run(**{CHECK: 1})
    if who != "anonymous":
        user = UserFactory.create()
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    response = client.get(URL)
    # Anonymous visitors are sent to sign in; signed-in non-staff get a 404.
    assert response.status_code == (302 if who == "anonymous" else 404)


def test_link_queries_do_not_grow_with_findings(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """Every finding's game is looked up in one query, and linked to its own."""
    run = _checked_run(**{CHECK: 4})
    games = GameFactory.create_batch(4, completed=True)
    for game in games:
        DataQualityFindingFactory.create(sync_run=run, subject=f"Game {game.cfbd_id}")

    # The count, the findings and the games.
    with django_assert_num_queries(3):
        rows = build_check_detail(CHECK, run, 1).rows

    assert {row.finding.subject: row.links[0][1] for row in rows} == {
        f"Game {game.cfbd_id}": f"/games/{game.pk}/" for game in games
    }
