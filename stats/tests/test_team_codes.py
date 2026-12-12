"""Tests for team profile URLs by abbreviation."""

import pytest
from django.test import Client
from django.urls import reverse

from stats.services.team_codes import (
    canonical_code,
    resolve_code,
    team_path,
    team_paths,
)
from stats.tests.factories import TeamSeasonFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _team(abbreviation: str):  # noqa: ANN202  # return type is the Team model
    """Create a team with a season and the given abbreviation."""
    season = TeamSeasonFactory.create(team__abbreviation=abbreviation)
    return season.team


def test_unique_abbreviation_is_the_canonical_code() -> None:
    """A unique abbreviation is upper-cased into the team's code."""
    team = _team("neb")
    assert canonical_code(team) == "NEB"
    assert team_path(team) == "/teams/NEB/"


@pytest.mark.parametrize("abbreviation", ["", "  ", "123"])
def test_blank_and_numeric_abbreviations_keep_the_pk_url(abbreviation: str) -> None:
    """Blank and all-digit codes cannot be told from a pk, so use the pk."""
    team = _team(abbreviation)
    assert canonical_code(team) is None
    assert team_path(team) == f"/teams/{team.pk}/"


def test_shared_abbreviation_is_not_a_code_for_either_team() -> None:
    """Two teams sharing an abbreviation (any case) both fall back to the pk."""
    a, b = _team("SC"), _team("sc")
    assert canonical_code(a) is None
    assert canonical_code(b) is None
    assert resolve_code("SC") is None


def test_team_paths_matches_team_path_in_one_query(django_assert_num_queries) -> None:  # noqa: ANN001  # pytest fixture
    """The batch helper agrees with the single helper and costs one query."""
    teams = [_team("AAA"), _team("BBB"), _team(""), _team("dup"), _team("DUP")]
    with django_assert_num_queries(1):
        paths = team_paths(teams)
    assert paths == {t.pk: team_path(t) for t in teams}


@pytest.mark.parametrize("code", ["NEB", "neb", "Neb"])
def test_code_url_serves_the_profile_for_any_case(client: Client, code: str) -> None:
    """The code works in any case; only the upper-case URL is served directly."""
    team = _team("NEB")
    response = client.get(f"/teams/{code}/")
    if code == "NEB":
        assert response.status_code == 200
        assert team.school in response.content.decode()
    else:
        assert response.status_code == 301
        assert response["Location"] == "/teams/NEB/"


def test_pk_url_redirects_to_the_code_keeping_the_query(client: Client) -> None:
    """The old pk URL answers 301 to the canonical URL with its query string."""
    team = _team("NEB")
    response = client.get(f"/teams/{team.pk}/?season=2025")
    assert response.status_code == 301
    assert response["Location"] == "/teams/NEB/?season=2025"


def test_pk_url_serves_teams_without_a_code(client: Client) -> None:
    """A team with no usable abbreviation is served at its pk URL."""
    team = _team("")
    assert client.get(f"/teams/{team.pk}/").status_code == 200


def test_unknown_code_is_404(client: Client) -> None:
    """A code nobody has answers 404."""
    assert client.get("/teams/ZZZZ/").status_code == 404


def test_export_by_code(client: Client) -> None:
    """The game-log export resolves a code; anonymous visitors go to sign-in."""
    team = _team("NEB")
    url = reverse("stats:team-game-log-export-code", kwargs={"code": "NEB"})
    assert url == "/teams/NEB/games/export/"
    assert client.get(url).status_code == 302
    assert team.abbreviation == "NEB"
