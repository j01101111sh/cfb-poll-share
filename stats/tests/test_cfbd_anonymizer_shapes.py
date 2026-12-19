"""Tests for the anonymizer's endpoint-specific record shapes and edge cases."""

import logging

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.services.cfbd_anonymizer import AnonymizationLeakError, Anonymizer

type Row = dict[str, JSONValue]


def _only(payload: JSONValue) -> Row:
    """Return the single object in an anonymized list body."""
    assert isinstance(payload, list)
    assert len(payload) == 1
    row = payload[0]
    assert isinstance(row, dict)
    return row


def _num(value: JSONValue) -> float:
    """Return ``value`` as a number, failing the test if it is not one."""
    assert isinstance(value, int | float)
    return value


def _team_row(**overrides: JSONValue) -> Row:
    """Return a real-looking ``/teams`` row with every optional part."""
    row: Row = {
        "id": 11,
        "school": "Real State",
        "mascot": "Wombats",
        "abbreviation": "RST",
        "alternateNames": ["RS", "Real St"],
        "classification": "fbs",
        "color": "#112233",
        "alternateColor": "#445566",
        "logos": ["https://real.example/500/11.png"],
        "twitter": "@RealState",
        "location": {
            "id": 77,
            "name": "Real Field",
            "city": "Realville",
            "zip": "12345",
            "latitude": 40.1,
            "longitude": -90.2,
            "elevation": "300",
            "timezone": "America/Chicago",
        },
    }
    row.update(overrides)
    return row


def test_team_row_rewrites_names_logos_colors_and_location() -> None:
    """A full team row loses every real name, link, color and coordinate."""
    anon = Anonymizer()
    out = _only(anon.anonymize("teams_fbs", [_team_row()]))
    assert out["school"] != "Real State"
    assert out["mascot"] != "Wombats"
    assert out["classification"] == "fbs"
    assert out["abbreviation"] != "RST"
    assert isinstance(out["alternateNames"], list)
    assert len(out["alternateNames"]) == 2
    assert out["color"] != "#112233"
    assert out["alternateColor"] != "#445566"
    logos = out["logos"]
    assert isinstance(logos, list)
    assert all("example.invalid" in str(logo) for logo in logos)
    assert str(out["twitter"]).endswith("Football")
    location = out["location"]
    assert isinstance(location, dict)
    assert location["name"] != "Real Field"
    assert location["city"] != "Realville"
    assert location["zip"] != "12345"
    assert location["latitude"] != 40.1
    assert location["longitude"] != -90.2
    assert location["id"] != 77
    assert location["elevation"] != "300"
    anon.assert_no_leaks("teams_fbs", out)


def test_team_row_keeps_missing_optional_parts_missing() -> None:
    """Null or absent optional fields stay as they were."""
    row = _team_row(
        mascot=None,
        abbreviation=None,
        color=None,
        alternateColor=None,
        logos=None,
        twitter=None,
        alternateNames=None,
        location=None,
    )
    out = _only(Anonymizer().anonymize("teams_fbs", [row]))
    for key in ("mascot", "abbreviation", "color", "alternateColor", "logos"):
        assert out[key] is None
    assert out["twitter"] is None
    assert out["location"] is None


def test_team_location_keeps_null_parts_null() -> None:
    """A stadium with only a name gets only a new name."""
    row = _team_row(location={"id": None, "name": "Real Field", "city": None})
    location = _only(Anonymizer().anonymize("teams_fbs", [row]))["location"]
    assert isinstance(location, dict)
    assert location["name"] != "Real Field"
    assert location["city"] is None
    assert location["id"] is None


def test_real_alternate_names_map_to_the_invented_alternates() -> None:
    """A real alternate spelling in another file becomes the invented one."""
    anon = Anonymizer()
    team = _only(anon.anonymize("teams_fbs", [_team_row()]))
    alternates = team["alternateNames"]
    assert isinstance(alternates, list)
    game = _only(
        anon.anonymize(
            "games_2025_regular",
            [{"id": 1, "homeTeam": "Real St", "awayTeam": "RS"}],
        )
    )
    assert game["homeTeam"] == alternates[1]
    assert game["awayTeam"] == alternates[0]


def test_conference_row_is_renamed_and_optional_abbreviation_kept_null() -> None:
    """A conference gets an invented name, id and abbreviation."""
    anon = Anonymizer()
    rows = anon.anonymize(
        "conferences",
        [
            {"id": 5, "name": "Real Conf", "shortName": "RC", "abbreviation": "RC"},
            {"id": 6, "name": "Other Conf", "shortName": "OC", "abbreviation": None},
        ],
    )
    assert isinstance(rows, list)
    first, second = rows
    assert isinstance(first, dict)
    assert isinstance(second, dict)
    assert first["name"] != "Real Conf"
    assert first["shortName"] == first["name"]
    assert first["abbreviation"] != "RC"
    assert first["id"] != 5
    assert second["abbreviation"] is None


def test_roster_rows_are_named_from_the_invented_id() -> None:
    """A roster row loses name, hometown, coordinates and recruit ids."""
    anon = Anonymizer()
    row: Row = {
        "id": "4567",
        "firstName": "Real",
        "lastName": "Player",
        "jersey": 12,
        "height": 74,
        "weight": 210,
        "homeCity": "Realville",
        "homeLatitude": 41.5,
        "homeLongitude": -88.1,
        "homeCountyFIPS": "17031",
        "recruitIds": ["111", "222"],
        "position": "QB",
    }
    out = _only(anon.anonymize("roster_real_state", [row]))
    assert (out["firstName"], out["lastName"]) != ("Real", "Player")
    assert out["id"] != "4567"
    assert out["homeCity"] != "Realville"
    assert out["homeLatitude"] != 41.5
    assert out["homeCountyFIPS"] != "17031"
    recruits = out["recruitIds"]
    assert isinstance(recruits, list)
    assert not {"111", "222"} & set(recruits)
    assert isinstance(out["jersey"], int)
    assert 1 <= out["jersey"] <= 99
    with pytest.raises(AnonymizationLeakError):
        anon.assert_no_leaks("roster_real_state", {"name": "Real Player"})


def test_roster_row_without_an_id_is_named_from_its_own_name() -> None:
    """Rows with no id still get invented names, and no id is made up."""
    row: Row = {
        "id": None,
        "firstName": "Real",
        "lastName": "Walkon",
        "height": None,
        "weight": None,
    }
    out = _only(Anonymizer().anonymize("roster_real_state", [row]))
    assert out["id"] is None
    assert out["lastName"] != "Walkon"
    assert out["height"] is None


def test_playoff_bowl_name_is_replaced_and_other_fields_kept() -> None:
    """Only the bowl name in a playoff object is a real name."""
    out = _only(
        Anonymizer().anonymize(
            "games_2025_postseason",
            [{"id": 9, "playoff": {"bowlName": "Real Bowl", "round": 1}}],
        )
    )
    playoff = out["playoff"]
    assert isinstance(playoff, dict)
    assert playoff["bowlName"] != "Real Bowl"
    assert playoff["round"] == 1


def test_possession_time_and_numeric_string_stats_are_nudged() -> None:
    """A clock stat stays a clock; other string stats stay numeric."""
    box: JSONValue = [
        {
            "id": 401000001,
            "teams": [
                {
                    "team": "Real State",
                    "homeAway": "home",
                    "points": 31,
                    "stats": [
                        {"category": "possessionTime", "stat": "31:15"},
                        {"category": "rushingYards", "stat": "150"},
                        {"category": "netPassingYards", "stat": "200"},
                        {"category": "totalYards", "stat": "350"},
                        {"category": "fumblesLost", "stat": "1"},
                        {"category": "interceptions", "stat": "2"},
                        {"category": "turnovers", "stat": "3"},
                    ],
                }
            ],
        }
    ]
    out = _only(Anonymizer().anonymize("games_teams_2025_week1", box))
    teams = out["teams"]
    assert isinstance(teams, list)
    team = teams[0]
    assert isinstance(team, dict)
    raw_stats = team["stats"]
    assert isinstance(raw_stats, list)
    stats = {s["category"]: s["stat"] for s in raw_stats if isinstance(s, dict)}
    minutes, _, seconds = str(stats["possessionTime"]).partition(":")
    assert minutes.isdigit()
    assert len(seconds) == 2
    values = {
        name: int(str(stat)) for name, stat in stats.items() if name != "possessionTime"
    }
    assert values["totalYards"] == values["rushingYards"] + values["netPassingYards"]
    assert values["turnovers"] == values["fumblesLost"] + values["interceptions"]


def test_athlete_names_and_player_rows_use_the_invented_player_id() -> None:
    """A box-score athlete and a player-season row get invented names."""
    anon = Anonymizer()
    box = _only(
        anon.anonymize(
            "games_players_2025_week1",
            [
                {
                    "id": 401000001,
                    "teams": [
                        {
                            "team": "Real State",
                            "categories": [
                                {
                                    "name": "passing",
                                    "types": [
                                        {
                                            "name": "YDS",
                                            "athletes": [
                                                {
                                                    "id": "4567",
                                                    "name": "Real Passer",
                                                    "stat": "250",
                                                },
                                                {"id": None, "name": "No Id"},
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        )
    )
    text = str(box)
    assert "Real Passer" not in text
    assert "'name': 'passing'" in text
    assert "'name': 'YDS'" in text
    season = _only(
        anon.anonymize(
            "stats_player_season_2025",
            [{"playerId": "4567", "player": "Real Passer", "team": "Real State"}],
        )
    )
    assert season["player"] != "Real Passer"
    anon.assert_no_leaks("games_players", box)


def test_player_row_without_an_id_hashes_the_name() -> None:
    """Without a playerId the name is replaced by a stable token."""
    out = _only(
        Anonymizer().anonymize("stats_player_season_2025", [{"player": "Some Person"}])
    )
    assert out["player"] != "Some Person"


def test_unknown_fields_are_hashed_and_warned_about_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A string with no rule is hashed, an empty one is kept, and one warning."""
    anon = Anonymizer()
    with caplog.at_level(logging.WARNING):
        out = anon.anonymize(
            "mystery",
            [{"surprise": "secret"}, {"surprise": "other"}, {"surprise": ""}],
        )
    assert isinstance(out, list)
    values = [r["surprise"] for r in out if isinstance(r, dict)]
    assert values[0] != "secret"
    assert str(values[0]).startswith("anon-")
    assert values[2] == ""
    assert sum("surprise" in r.getMessage() for r in caplog.records) == 1


def test_unknown_lists_and_scalars_are_anonymized_generically() -> None:
    """Strings, numbers and nested lists inside unknown lists are rewritten."""
    out = Anonymizer().anonymize(
        "mystery",
        [{"things": ["abc", 12, [5.5, "def"], None, True]}, "loose", 7],
    )
    assert isinstance(out, list)
    row = out[0]
    assert isinstance(row, dict)
    things = row["things"]
    assert isinstance(things, list)
    assert str(things[0]).startswith("anon-")
    assert things[3] is None
    assert things[4] is True
    assert out[1] == "loose"
    assert out[2] == 7


def test_non_list_body_is_anonymized_as_a_value() -> None:
    """A dict at the root is handled, and the info endpoint passes through."""
    anon = Anonymizer()
    assert anon.anonymize("info", {"patronLevel": 0}) == {"patronLevel": 0}
    out = anon.anonymize("mystery", {"name": "word"})
    assert isinstance(out, dict)
    assert out["name"] != "word"


def test_lines_spreads_totals_and_moneylines_are_rebuilt() -> None:
    """Spreads keep their sign; the formatted text agrees; moneylines keep sign."""
    line_a: Row = {
        "provider": "Real Book",
        "spread": -7,
        "spreadOpen": -6.5,
        "overUnder": 55.5,
        "overUnderOpen": 54.0,
        "homeMoneyline": -300,
        "awayMoneyline": 250,
        "formattedSpread": "Real State -7",
    }
    line_b: Row = {"provider": "Other Book", "spread": 3.5, "formattedSpread": "x -3.5"}
    line_c: Row = {"provider": "Third", "spread": 0, "formattedSpread": "PICK"}
    line_d: Row = {"provider": "Fourth", "spread": None, "formattedSpread": "Even"}
    line_e: Row = {"provider": "Fifth", "formattedSpread": "Some Team -4"}
    line_f: Row = {"provider": "Sixth", "spread": 0, "formattedSpread": "Real State 0"}
    body: JSONValue = [
        {
            "id": 401000001,
            "homeTeam": "Real State",
            "awayTeam": "Other Tech",
            "lines": [line_a, line_b, line_c, line_d, line_e, line_f, "odd"],
        },
        {"id": 2, "lines": None},
    ]
    anon = Anonymizer()
    out = anon.anonymize("lines_2025_regular", body)
    assert isinstance(out, list)
    game = out[0]
    assert isinstance(game, dict)
    lines = game["lines"]
    assert isinstance(lines, list)
    first, second, third, fourth, fifth, sixth, _ = lines
    assert isinstance(first, dict)
    assert _num(first["spread"]) < 0
    assert str(first["formattedSpread"]).startswith(str(game["homeTeam"]))
    assert _num(first["homeMoneyline"]) < 0 < _num(first["awayMoneyline"])
    assert _num(first["overUnder"]) * 2 == int(_num(first["overUnder"]) * 2)
    assert isinstance(second, dict)
    assert _num(second["spread"]) > 0
    assert str(second["formattedSpread"]).startswith(str(game["awayTeam"]))
    assert isinstance(third, dict)
    assert third["formattedSpread"] == "PICK"
    assert isinstance(fourth, dict)
    assert fourth["formattedSpread"] == "Even"
    assert isinstance(fifth, dict)
    assert str(fifth["formattedSpread"]).startswith("anon-")
    assert isinstance(sixth, dict)
    assert str(sixth["formattedSpread"]).endswith(" 0")


def test_poll_points_never_rise_as_the_rank_gets_worse() -> None:
    """Points are capped by the better-ranked team's points in each poll."""
    ranks: list[JSONValue] = [
        {"rank": r, "school": f"Team {r}", "points": 1000 - r * 5} for r in (3, 1, 2)
    ]
    ranks.append({"rank": 4, "school": "Team 4", "points": None})
    body: JSONValue = [
        {
            "season": 2025,
            "week": 5,
            "polls": [{"poll": "AP Top 25", "ranks": ranks}, "odd", {"poll": "x"}],
        },
        {"season": 2025, "week": 6, "polls": None},
    ]
    out = Anonymizer().anonymize("rankings_2025", body)
    assert isinstance(out, list)
    week = out[0]
    assert isinstance(week, dict)
    polls = week["polls"]
    assert isinstance(polls, list)
    poll = polls[0]
    assert isinstance(poll, dict)
    out_ranks = poll["ranks"]
    assert isinstance(out_ranks, list)
    ordered = sorted(
        (r for r in out_ranks if isinstance(r, dict)),
        key=lambda r: _num(r["rank"]),
    )
    points = [r["points"] for r in ordered if isinstance(r["points"], int)]
    assert points == sorted(points, reverse=True)


def test_box_score_and_game_edge_cases_are_left_alone() -> None:
    """Games with no teams or stats, and unplayed games, do not break."""
    anon = Anonymizer()
    box = anon.anonymize(
        "games_teams_2025_week1",
        [
            {"id": 1, "teams": None},
            {"id": 2, "teams": ["odd", {"team": "Real State", "stats": None}]},
        ],
    )
    assert isinstance(box, list)
    game = _only(
        anon.anonymize(
            "games_2025_regular",
            [{"id": 3, "homePoints": None, "awayPoints": None, "startDate": None}],
        )
    )
    assert game["homePoints"] is None


def test_sanitize_survey_keeps_values_only_for_vocabulary_fields() -> None:
    """Value lists are dropped from a survey except enumerations."""
    clean = Anonymizer().sanitize_survey(
        {
            "classification": {"values": ["fbs", "fcs"], "nulls": 0},
            "homePoints[]": {"values": [1, 2], "nulls": 1},
        }
    )
    assert clean["classification"]["values"] == ["fbs", "fcs"]
    assert "values" not in clean["homePoints[]"]
    assert clean["homePoints[]"]["nulls"] == 1


def test_leak_check_finds_names_inside_longer_text() -> None:
    """A real team name inside a note is a leak; an invented one is not."""
    anon = Anonymizer()
    anon.anonymize("games_2025_regular", [{"id": 1, "homeTeam": "Real State"}])
    fake = anon.team_name("Real State")
    anon.assert_no_leaks("ok", {"note": f"{fake} won"})
    with pytest.raises(AnonymizationLeakError, match="still in the output"):
        anon.assert_no_leaks("bad", {"note": "Real State won big"})
    with pytest.raises(AnonymizationLeakError, match="real team name"):
        anon.assert_no_leaks("bad", ["Real State"])
