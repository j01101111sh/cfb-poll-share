"""Check the sync parsers against recorded CFBD responses (E5-20).

The recordings are anonymized: invented names and ids and nudged numbers, with
the keys, types, nulls, enumerations and edge cases of the real 2025 responses
(see ``core/tests/fixtures/cfbd/README.md``). These tests only run for fixtures
made by ``manage.py record_cfbd_fixtures`` (named in ``recorded_manifest.json``).
The hand-written ``*_example.json`` files are covered by the per-sync tests. A
parser that silently drops most of a real response fails here, which is the
failure the hand-written files hid.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from core.tests.support.cfbd_fixtures import (
    CFBD_FIXTURES_DIR,
    JSONValue,
    load_cfbd_fixture,
)
from stats.models import SeasonType
from stats.services import (
    quota_monitor,
    sync_games,
    sync_lines,
    sync_player_season_stats,
    sync_players,
    sync_polls,
    sync_team_season_stats,
    sync_teams,
)
from stats.services.game_stat_sources import PLAYER_GAME_STATS, TEAM_GAME_STATS

MANIFEST = CFBD_FIXTURES_DIR / "recorded_manifest.json"


def _recorded_names() -> list[str]:
    """Return the fixture names the recorder wrote, or none before a recording."""
    if not MANIFEST.is_file():
        return []
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return sorted(manifest.get("files", {}))


def _parsed_count(name: str, payload: JSONValue) -> int | None:
    """Return how many records the matching parser produced, or None if untested."""
    parsers: dict[str, Callable[[JSONValue], int]] = {
        "teams": lambda p: len(sync_teams.parse_teams(p)),
        "conferences": lambda p: len(sync_teams.parse_conferences(p)),
        "lines": lambda p: len(sync_lines.parse_lines(p)),
        "rankings": lambda p: len(sync_polls.parse_polls(p)),
        "roster": lambda p: len(sync_players.parse_roster(p)),
        "stats_season_advanced": lambda p: len(
            sync_team_season_stats.parse_advanced(p)
        ),
        "stats_season": lambda p: len(sync_team_season_stats.parse_basic(p)),
        "stats_player_season": lambda p: len(
            sync_player_season_stats.parse_player_stats(p)
        ),
    }
    for prefix in sorted(parsers, key=len, reverse=True):
        if name == prefix or name.startswith(f"{prefix}_"):
            return parsers[prefix](payload)
    if name.startswith("games_2") and "regular" in name:
        return len(sync_games.parse_games(payload, SeasonType.REGULAR))
    if name.startswith("games_2") and "postseason" in name:
        return len(sync_games.parse_games(payload, SeasonType.POSTSEASON))
    return None


@pytest.mark.parametrize("name", _recorded_names())
def test_parser_keeps_records_from_a_real_response(name: str) -> None:
    """Every recorded response yields records, and games are not dropped."""
    payload = load_cfbd_fixture(name)
    if name == "info":
        limit, used, remaining, _ = quota_monitor.parse_info(payload)
        assert remaining is not None or used is not None or limit is not None
        return
    count = _parsed_count(name, payload)
    if count is None:
        pytest.skip(f"{name} is read by the per-sync tests")
    assert count > 0
    if name.startswith("games_2") and isinstance(payload, list):
        assert count == len(payload), "records were dropped while parsing"
    if name == "teams" and isinstance(payload, list):
        # Only FBS and FCS rows are kept; CFBD also lists Division II and III.
        wanted = [
            t
            for t in payload
            if isinstance(t, dict) and t.get("classification") in ("fbs", "fcs")
        ]
        assert count == len(wanted), "FBS or FCS teams were dropped while parsing"


def _load_list(name: str) -> list[dict[str, JSONValue]]:
    """Return a recording that is a list of objects."""
    payload = load_cfbd_fixture(name)
    assert isinstance(payload, list)
    return [item for item in payload if isinstance(item, dict)]


needs_recordings = pytest.mark.skipif(
    not MANIFEST.is_file(), reason="no recorded CFBD fixtures yet"
)


@needs_recordings
def test_info_reports_the_free_tier_figures() -> None:
    """``/info`` uses ``monthlyLimit``, ``usedCalls``, ``remainingCalls``, ``resetAt``."""
    limit, used, remaining, resets_at = quota_monitor.parse_info(
        load_cfbd_fixture("info")
    )
    assert limit == 1000
    assert used is not None
    assert remaining == limit - used
    assert resets_at is not None


@needs_recordings
@pytest.mark.parametrize("name", ["lines_2025_regular", "lines_2025_postseason"])
def test_spread_is_from_the_home_perspective(name: str) -> None:
    """Negative means the home team is favored, and ``formattedSpread`` agrees.

    Checked on every recorded line, so a flipped convention fails here and not
    on the first real sync.
    """
    records = sync_lines.parse_lines(load_cfbd_fixture(name))
    checked = [r for r in records if r.spread is not None]
    assert checked
    for record in checked:
        assert record.formatted_spread is not None
        assert record.spread is not None
        assert sync_lines.spread_matches(
            record.spread, record.formatted_spread, record.home_team, record.away_team
        ), record


@needs_recordings
def test_games_have_no_status_field_and_cover_fcs() -> None:
    """``/games`` returns FCS games and sends ``completed``, never ``status``."""
    games = _load_list("games_2025_regular") + _load_list("games_2025_postseason")
    assert all("status" not in game for game in games)
    assert all(isinstance(game["completed"], bool) for game in games)
    parsed = sync_games.parse_games(list(games), SeasonType.REGULAR)
    classes = {side.classification.name for g in parsed for side in (g.home, g.away)}
    assert {"FBS", "FCS"} <= classes


@needs_recordings
def test_teams_lists_lower_divisions_in_lowercase() -> None:
    """``/teams`` classification is lowercase and includes ``ii`` and ``iii``."""
    values = {t["classification"] for t in _load_list("teams")}
    assert {"fbs", "fcs"} <= values <= {"fbs", "fcs", "ii", "iii"}


@needs_recordings
def test_team_season_stats_cover_fbs_only() -> None:
    """``/stats/season`` and its advanced twin return FBS conferences only."""
    fcs_conferences = {
        str(t["conference"])
        for t in _load_list("teams")
        if t["classification"] == "fcs"
    }
    for name in ("stats_season", "stats_season_advanced"):
        assert {str(r["conference"]) for r in _load_list(name)}.isdisjoint(
            fcs_conferences
        ), name


def _defined_fields(endpoint: str) -> set[str]:
    """Return ``source_field`` of every seeded definition read from ``endpoint``."""
    seed = json.loads(
        (
            Path(__file__).resolve().parents[1] / "data" / "stat_definitions.json"
        ).read_text(encoding="utf-8")
    )
    return {
        d["source_field"]
        for d in seed["definitions"]
        if d["source_endpoint"] == endpoint
    }


def _leaf_paths(record: dict[str, JSONValue], prefix: str = "") -> set[str]:
    """Return dotted paths of every non-object value in ``record``."""
    paths: set[str] = set()
    for key, value in record.items():
        if isinstance(value, dict):
            paths |= _leaf_paths(value, f"{prefix}{key}.")
        else:
            paths.add(f"{prefix}{key}")
    return paths


@needs_recordings
def test_advanced_definitions_name_real_keys() -> None:
    """Every advanced stat definition points at a key CFBD really sends."""
    real: set[str] = set()
    for record in _load_list("stats_season_advanced"):
        real |= _leaf_paths(record)
    assert _defined_fields("stats/season/advanced") <= real


def _dicts(value: JSONValue) -> list[dict[str, JSONValue]]:
    """Return the objects in ``value`` if it is a list, else nothing."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


@needs_recordings
def test_game_stat_maps_name_real_categories() -> None:
    """Every box-score map entry matches a category or type CFBD really sends."""
    team_categories = {
        str(stat["category"])
        for name in ("games_teams_2025_week1", "games_teams_2025_postseason1")
        for game in _load_list(name)
        for team in _dicts(game["teams"])
        for stat in _dicts(team["stats"])
    }
    assert set(TEAM_GAME_STATS) <= team_categories
    player_types = {
        (str(cat["name"]), str(kind["name"]))
        for game in _load_list("games_players_2025_week1")
        for team in _dicts(game["teams"])
        for cat in _dicts(team["categories"])
        for kind in _dicts(cat["types"])
    }
    assert set(PLAYER_GAME_STATS) <= player_types


@needs_recordings
def test_roster_class_years_are_one_to_four_or_unknown() -> None:
    """The recorded roster has ``0`` and 2025 in ``year``; neither is a class year."""
    raw = {r["year"] for r in _load_list("roster")}
    assert not raw <= {1, 2, 3, 4}, "the recording no longer shows the placeholders"
    rows = sync_players.parse_roster(load_cfbd_fixture("roster"))
    assert {r.class_year for r in rows} <= {None, 1, 2, 3, 4}


@needs_recordings
def test_poll_names_split_into_kept_and_ignored() -> None:
    """Only the AP, Coaches and Committee polls are kept, never lower divisions."""
    names = {
        str(poll["poll"])
        for row in _load_list("rankings_2025")
        for poll in _dicts(row["polls"])
    }
    kept = {n for n in names if sync_polls.classify_poll(n) is not None}
    assert kept
    assert kept <= {"AP Top 25", "Coaches Poll", "Playoff Committee Rankings"}
    assert all("Division" not in n and "FCS" not in n for n in kept)


@needs_recordings
def test_games_without_scores_are_lower_division_only() -> None:
    """In the 2025 recording, finished games with no score are all Division II.

    This is why ``cancelled`` has not mattered yet (E5-22): no FBS or FCS game
    needed it. If a re-recording breaks this, raise that issue's priority.
    """
    games = _load_list("games_2025_regular") + _load_list("games_2025_postseason")
    missing = [g for g in games if g["homePoints"] is None or g["awayPoints"] is None]
    assert missing, "the recorder is meant to keep these rows"
    assert all(
        g["homeClassification"] not in ("fbs", "fcs")
        and g["awayClassification"] not in ("fbs", "fcs")
        for g in missing
    )


@needs_recordings
def test_recorded_unplayed_game_is_cancelled_and_a_forfeit_is_not() -> None:
    """A finished game with no scores is cancelled; one with a single score is not.

    The two real 2025 games without scores (E5-22) survive anonymizing: one has
    neither score (a cancellation) and one has a score for a single side (a
    forfeit). Both are Division II, so the sync does not store them, but the
    parser still has to call them right.
    """
    games = _load_list("games_2025_regular")
    neither = {
        g["id"] for g in games if g["homePoints"] is None and g["awayPoints"] is None
    }
    one_side = {
        g["id"] for g in games if (g["homePoints"] is None) != (g["awayPoints"] is None)
    }
    assert neither
    assert one_side
    records = {
        r.cfbd_id: r
        for r in sync_games.parse_games(
            load_cfbd_fixture("games_2025_regular"), SeasonType.REGULAR
        )
    }
    assert all(records[int(str(i))].cancelled is True for i in neither)
    assert all(records[int(str(i))].cancelled is False for i in one_side)
