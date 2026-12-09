"""Tests for seeding the dev database from CFBD web exporter CSVs."""

import shutil
import zipfile
from io import StringIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import models
from pytest_django.fixtures import Settings

from stats.models import (
    ApiCallLog,
    BettingLine,
    Conference,
    Game,
    Player,
    PlayerGameStat,
    PlayerSeason,
    PlayerSeasonStat,
    Poll,
    PollEntry,
    SyncRun,
    Team,
    TeamGameStat,
    TeamRating,
    TeamSeason,
    TeamSeasonStat,
)
from stats.services import sync_teams as teams_module
from stats.services.exporter_import import coerce
from stats.services.exporter_import.build import build_snapshots, choose_seasons
from stats.services.exporter_import.datasets import Dataset, detect
from stats.services.exporter_import.errors import ExporterImportError
from stats.services.exporter_import.reader import (
    ExporterFile,
    open_sources,
    read_files,
)

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "exporter"
CSV_DIR = FIXTURES / "csv"
JSON_DIR = FIXTURES / "json"

# Every table a seed writes, for comparing two seeds row by row.
SEEDED_MODELS: tuple[type[models.Model], ...] = (
    Conference,
    Team,
    TeamSeason,
    Game,
    TeamGameStat,
    TeamSeasonStat,
    Player,
    PlayerSeason,
    PlayerGameStat,
    PlayerSeasonStat,
    Poll,
    PollEntry,
    BettingLine,
    TeamRating,
)
# Values that depend on when a seed ran, not on what it read.
CLOCK_FIELDS = frozenset(
    {"first_seen_at", "available_from", "created_at", "updated_at", "fetched_at"}
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any HTTP call and skip logo downloads: the importer never goes online."""

    def refuse(*args: object, **kwargs: object) -> None:
        """Raise, so a test fails if anything tries to use the network."""
        raise AssertionError("The exporter import must not use the network")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


def _run(*args: str) -> str:
    """Run ``seed_dev_data`` and return what it printed."""
    out = StringIO()
    call_command("seed_dev_data", *args, stdout=out)
    return out.getvalue()


def _dump() -> dict[str, list[dict[str, Any]]]:
    """Return every seeded table as sorted lists of plain values.

    Primary keys and clock-dependent columns are left out; foreign keys stay, so
    two seeds only match if they link rows the same way (the test flushes the
    database between them, which also restarts the key sequences).
    """
    dump: dict[str, list[dict[str, Any]]] = {}
    for model in SEEDED_MODELS:
        names = [
            field.attname
            for field in model._meta.concrete_fields
            if field.attname not in CLOCK_FIELDS and not field.primary_key
        ]
        rows = list(model._default_manager.values(*names))
        dump[model.__name__] = sorted(rows, key=repr)
    return dump


def _copy(source: Path, target: Path, *, rename: bool = False) -> Path:
    """Copy the CSV fixtures to ``target``; ``rename`` gives them meaningless names."""
    target.mkdir(parents=True, exist_ok=True)
    for index, path in enumerate(sorted(source.glob("*.csv"))):
        shutil.copy(path, target / (f"download ({index}).csv" if rename else path.name))
    return target


def test_datasets_are_found_by_header_not_file_name(tmp_path: Path) -> None:
    """Renamed downloads are still recognised, and every fixture file is."""
    folder = _copy(CSV_DIR, tmp_path / "csv", rename=True)
    with open_sources([str(folder)]) as paths:
        result = read_files(paths)
    assert not result.problems
    found = {file.dataset for file in result.files}
    assert found == set(Dataset)


def test_headers_match_without_regard_to_case_or_spacing() -> None:
    """``Game Id``, ``GameId`` and ``game_id`` name the same column."""
    spec = detect(["GameId", "stat_category", "STAT", "Team", "HomeAway"])
    assert spec is not None
    assert spec.dataset is Dataset.GAMES_TEAMS


def test_an_unrecognised_file_is_reported_and_nothing_is_imported(
    tmp_path: Path,
) -> None:
    """A CSV that is not an exporter dataset names itself in the error."""
    folder = _copy(CSV_DIR, tmp_path / "csv")
    (folder / "notes.csv").write_text("colour,size\nred,3\n", encoding="utf-8")
    with pytest.raises(CommandError, match=r"notes\.csv: not a recognised"):
        _run("--from-csv", str(folder))
    assert not Game.objects.exists()
    assert not SyncRun.objects.exists()


def test_missing_columns_are_named_with_the_file(tmp_path: Path) -> None:
    """A games file without its Week column says so, and imports nothing."""
    folder = tmp_path / "csv"
    folder.mkdir()
    lines = (CSV_DIR / "games.csv").read_text(encoding="utf-8").splitlines()
    header = lines[0].split(",")
    drop = header.index("Week")
    trimmed = [
        ",".join(c for i, c in enumerate(row.split(",")) if i != drop)
        for row in lines[:1]
    ]
    (folder / "my games.csv").write_text("\n".join(trimmed) + "\n", encoding="utf-8")
    with pytest.raises(CommandError, match=r"my games\.csv.*missing columns: week"):
        _run("--from-csv", str(folder))
    assert not Game.objects.exists()


def test_every_problem_file_is_listed_in_one_error(tmp_path: Path) -> None:
    """Two bad files are both named, so one run fixes them all."""
    folder = _copy(CSV_DIR, tmp_path / "csv")
    (folder / "a.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (folder / "b.csv").write_text("", encoding="utf-8")
    with pytest.raises(CommandError) as caught:
        _run("--from-csv", str(folder))
    assert "a.csv" in str(caught.value)
    assert "b.csv: the file is empty" in str(caught.value)


def test_a_zip_is_unpacked_and_an_unsafe_one_refused(tmp_path: Path) -> None:
    """A zip of CSVs works; a member that escapes the folder is an error."""
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as archive:
        for path in CSV_DIR.glob("*.csv"):
            archive.write(path, f"exports/{path.name}")
    with open_sources([str(good)]) as paths:
        assert len(paths) == len(list(CSV_DIR.glob("*.csv")))
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as archive:
        archive.writestr("../escape.csv", "a,b\n")
    with pytest.raises(ExporterImportError, match="unsafe"), open_sources([str(evil)]):
        pytest.fail("an unsafe archive must not open")
    assert not (tmp_path.parent / "escape.csv").exists()


def test_a_missing_source_is_an_error(tmp_path: Path) -> None:
    """A path that does not exist is named."""
    with (
        pytest.raises(ExporterImportError, match="does not exist"),
        open_sources([str(tmp_path / "nope")]),
    ):
        pytest.fail("a missing source must not open")


@pytest.mark.django_db(transaction=True)
def test_the_csv_seed_equals_replaying_the_recorded_json() -> None:
    """The same rows result from the CSVs and from the JSON they stand for."""
    # Flushing restarts the key sequences, so both seeds number rows alike.
    call_command("flush", "--no-input", verbosity=0)
    output = _run("--from-csv", str(CSV_DIR))
    from_csv = _dump()
    assert from_csv["Game"], "the CSV seed stored no games"
    call_command("flush", "--no-input", verbosity=0)
    _run("--from", str(JSON_DIR))
    from_json = _dump()
    assert from_csv == from_json
    assert "0 CFBD calls" in output


def test_the_seed_uses_no_cfbd_calls_and_skips_what_cannot_be_placed() -> None:
    """Nothing is logged as an API call; unplaceable rows are counted, not stored."""
    output = _run("--from-csv", str(CSV_DIR))
    assert ApiCallLog.objects.count() == 0
    run = SyncRun.objects.get()
    assert run.status == SyncRun.Status.SUCCEEDED
    # Dropped before the syncs: an athlete the roster cannot identify, a school
    # the teams CSV lacks, and a betting line for a game the games CSV lacks.
    assert "Skipped 1 player box score rows with no unique athlete id" in output
    assert "Skipped 1 poll ranks for a school with no team id" in output
    assert "Skipped 1 betting lines for a game not in the games CSV" in output


def test_games_without_an_fbs_or_fcs_team_are_not_stored() -> None:
    """The Division II game in the CSV never reaches the database."""
    _run("--from-csv", str(CSV_DIR))
    assert set(Game.objects.values_list("cfbd_id", flat=True)) == {5001, 5002, 5004}


def test_box_scores_get_their_team_ids_from_the_games_csv() -> None:
    """Team stats land on the right side of the game."""
    _run("--from-csv", str(CSV_DIR))
    game = Game.objects.get(cfbd_id=5001)
    assert (
        TeamGameStat.objects.filter(game=game).values("team_season").distinct().count()
        == 2
    )
    assert PlayerGameStat.objects.filter(game=game).count() == 3


def test_seeding_again_is_refused_then_idempotent_with_force() -> None:
    """A populated database needs ``--force``, and a forced rerun changes nothing."""
    _run("--from-csv", str(CSV_DIR))
    before = _dump()
    with pytest.raises(CommandError, match="--force"):
        _run("--from-csv", str(CSV_DIR))
    _run("--from-csv", str(CSV_DIR), "--force")
    assert _dump() == before


def test_it_refuses_production_settings(settings: Settings) -> None:
    """Outside the dev and test settings nothing is read or written."""
    settings.SETTINGS_MODULE = "config.settings.prod"
    with pytest.raises(CommandError, match="Refusing to seed"):
        _run("--from-csv", str(CSV_DIR))
    assert not Game.objects.exists()


def test_from_csv_cannot_be_combined_with_other_sources() -> None:
    """``--from-csv`` stands alone."""
    with pytest.raises(CommandError, match="on its own"):
        _run("--from-csv", str(CSV_DIR), "--from", str(JSON_DIR))


def test_teams_and_rosters_need_a_season_when_the_data_names_none_or_many() -> None:
    """Undated files cannot guess which season they belong to."""
    teams = ExporterFile("t.csv", Dataset.TEAMS, ("Id",), ())
    games = [
        ExporterFile(
            "g.csv",
            Dataset.GAMES,
            ("Season",),
            ({"season": "2024"}, {"season": "2025"}),
        ),
    ]
    with pytest.raises(ExporterImportError, match="--season"):
        choose_seasons([teams, *games], None)
    assert choose_seasons([teams, *games], 2025) == [2025]
    assert choose_seasons(games, None) == [2024, 2025]
    only_teams = [teams]
    with pytest.raises(ExporterImportError, match="--season"):
        choose_seasons(only_teams, None)


def test_building_writes_one_snapshot_per_season(tmp_path: Path) -> None:
    """The manifest lists each body with the endpoint and params the syncs ask for."""
    with open_sources([str(CSV_DIR)]) as paths:
        built = build_snapshots(read_files(paths), None, tmp_path / "out")
    assert [d.name for d in built.directories] == ["season-2025"]
    manifest = (built.directories[0] / "recorded_manifest.json").read_text(
        encoding="utf-8"
    )
    assert '"/games/teams"' in manifest
    assert '"seasonType": "postseason"' in manifest


def test_advanced_stats_are_nested_from_flattened_columns() -> None:
    """``Offense FieldPosition AverageStart`` becomes a nested object."""
    from stats.services.exporter_import import convert

    file = ExporterFile(
        "adv.csv",
        Dataset.STATS_ADVANCED,
        ("Season", "Team", "Offense FieldPosition AverageStart", "Defense TotalPPA"),
        (
            {
                "season": "2025",
                "team": "Alder State",
                "offensefieldpositionaveragestart": "31.5",
                "defensetotalppa": "-4",
            },
        ),
    )
    (record,) = convert.advanced_body(file)
    assert record == {
        "season": 2025,
        "team": "Alder State",
        "conference": None,
        "offense": {"fieldPosition": {"averageStart": 31.5}},
        "defense": {"totalPPA": -4},
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12", 12), ("12.0", 12), ("", None), ("x", None), ("1.5", None)],
)
def test_to_int(text: str, expected: int | None) -> None:
    """Whole numbers only; blanks and junk are None."""
    assert coerce.to_int(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("5", 5), ("-3", -3), ("2.5", 2.5), ("", None), ("nan", None)],
)
def test_to_number(text: str, expected: float | None) -> None:
    """Integers stay integers, decimals stay floats, junk is None."""
    assert coerce.to_number(text) == expected


def test_lists_and_booleans_parse() -> None:
    """The exporter writes lists as ``[ 0, 7 ]`` and booleans as ``true``."""
    assert coerce.to_list("[ 0, 7, 0, 14 ]") == [0, 7, 0, 14]
    assert coerce.to_list("not a list") is None
    assert coerce.to_bool("TRUE") is True
    assert coerce.to_bool("") is None
