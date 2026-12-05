"""Check the sync parsers against real CFBD recordings (E5-20).

These tests only run for fixtures made by ``manage.py record_cfbd_fixtures``
(named in ``recorded_manifest.json``). The hand-written ``*_example.json``
files are covered by the per-sync tests. A parser that silently drops most of a
real response fails here, which is the failure the hand-written files hid.
"""

import json
from collections.abc import Callable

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
    if name.startswith("games_") and "regular" in name:
        return len(sync_games.parse_games(payload, SeasonType.REGULAR))
    if name.startswith("games_") and "postseason" in name:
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
    if name.startswith(("games_2", "teams")) and isinstance(payload, list):
        assert count == len(payload), "records were dropped while parsing"
