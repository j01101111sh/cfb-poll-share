"""Record real CFBD responses as test fixtures (E5-20).

The sync parsers were first written against ``cfbd-python`` types, not live
responses. ``record_all`` requests one response per endpoint the syncs use,
keeps a small, varied sample of each as a fixture, and writes a manifest that
surveys the *whole* body (field names, types, null counts, short value lists)
so shape questions can be answered without committing megabytes of data.

Every body is run through ``Anonymizer`` before it is written, so real CFBD
records are never saved (CFBD's terms do not allow republishing its data and
this repository is public). The manifest keeps the *shape* of the real bodies
(paths, types, null counts) but not their values, apart from vocabulary fields.

Calls go through the normal ``CfbdClient``, so they are logged in the quota
ledger like any other. Nothing here is imported by page requests or syncs.
"""

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, cast

from stats.services.cfbd_anonymizer import MARKER, Anonymizer, kind_of
from stats.services.cfbd_client import JSONValue, ParamValue, ResponseSource

logger = logging.getLogger(__name__)

MANIFEST_NAME: Final = "recorded_manifest.json"
# A value list is kept in the survey only while it stays this short.
_MAX_DISTINCT_VALUES: Final = 12

type Record = dict[str, JSONValue]
type KeyFunc = Callable[[Record], str]


def key_of(record: Record, *fields: str) -> str:
    """Return a stable string key made of the named fields of ``record``."""
    return json.dumps([record.get(name) for name in fields])


@dataclass(frozen=True, slots=True)
class RecordingSpec:
    """One request to record and how to trim its body.

    Attributes:
        name: Fixture file name without ``.json``.
        endpoint: CFBD path, as the sync requests it.
        params: Query parameters, as the sync sends them.
        group_of: Key that keeps records of one group together (for example a
            team, so a team's stat rows are all kept or all dropped).
        signature_of: Groups whose signature is rarest are kept first, so the
            fixture shows every variety (FCS opponents, unplayed games, null
            spreads, missing scores) before it fills up with the common kind.
        always_keep: Groups whose first record matches are kept before anything
            else (up to ``groups``): records the sample must not lose.
        groups: How many groups the fixture keeps.
    """

    name: str
    endpoint: str
    params: Mapping[str, ParamValue] = field(default_factory=dict)
    group_of: KeyFunc = lambda record: json.dumps(record, sort_keys=True)
    signature_of: KeyFunc = lambda record: ""
    always_keep: Callable[[Record], bool] = lambda record: False
    groups: int = 6


def _first_line(record: Record) -> str:
    """Signature of a betting-lines record: does any line carry a spread?"""
    lines = record.get("lines")
    if not isinstance(lines, list):
        return "no-lines"
    spreads = [
        isinstance(line, dict) and line.get("spread") is not None for line in lines
    ]
    return json.dumps([any(spreads), all(spreads), len(lines) > 1])


def build_specs(season: int) -> list[RecordingSpec]:
    """Return every request the syncs make, for one season.

    The count is the quota cost of a recording run (15 calls).
    """
    year: dict[str, ParamValue] = {"year": season}
    regular: dict[str, ParamValue] = {"year": season, "seasonType": "regular"}
    post: dict[str, ParamValue] = {"year": season, "seasonType": "postseason"}
    game_regular: dict[str, ParamValue] = {**regular, "week": 1}
    game_post: dict[str, ParamValue] = {**post, "week": 1}

    def no_score(record: Record) -> bool:
        """Whether a game has no score for one side (CFBD sends no ``status``)."""
        return record.get("homePoints") is None or record.get("awayPoints") is None

    def games_signature(record: Record) -> str:
        """Group games by finish state, classification and venue."""
        return key_of(
            record,
            "status",
            "completed",
            "homeClassification",
            "awayClassification",
            "neutralSite",
        )

    return [
        RecordingSpec("info", "/info", groups=1),
        RecordingSpec("conferences", "/conferences", groups=1000),
        RecordingSpec(
            "teams",
            "/teams",
            year,
            signature_of=lambda r: key_of(r, "classification"),
            groups=10,
        ),
        RecordingSpec(
            f"games_{season}_regular",
            "/games",
            regular,
            signature_of=games_signature,
            always_keep=no_score,
            groups=12,
        ),
        RecordingSpec(
            f"games_{season}_postseason",
            "/games",
            post,
            signature_of=games_signature,
            always_keep=no_score,
            groups=6,
        ),
        RecordingSpec(
            f"lines_{season}_regular",
            "/lines",
            regular,
            signature_of=_first_line,
            groups=8,
        ),
        RecordingSpec(
            f"lines_{season}_postseason",
            "/lines",
            post,
            signature_of=_first_line,
            groups=4,
        ),
        RecordingSpec(
            f"rankings_{season}",
            "/rankings",
            year,
            group_of=lambda r: key_of(r, "seasonType", "week"),
            groups=4,
        ),
        RecordingSpec(
            "roster",
            "/roster",
            year,
            group_of=lambda r: key_of(r, "team"),
            groups=3,
        ),
        RecordingSpec(
            "stats_season",
            "stats/season",
            year,
            group_of=lambda r: key_of(r, "team"),
            signature_of=lambda r: key_of(r, "conference"),
            groups=6,
        ),
        RecordingSpec(
            "stats_season_advanced",
            "stats/season/advanced",
            year,
            group_of=lambda r: key_of(r, "team"),
            groups=4,
        ),
        RecordingSpec(
            "stats_player_season",
            "stats/player/season",
            year,
            group_of=lambda r: key_of(r, "team"),
            groups=2,
        ),
        RecordingSpec(
            f"games_teams_{season}_week1",
            "/games/teams",
            game_regular,
            group_of=lambda r: key_of(r, "id"),
            groups=3,
        ),
        RecordingSpec(
            f"games_players_{season}_week1",
            "/games/players",
            game_regular,
            group_of=lambda r: key_of(r, "id"),
            groups=2,
        ),
        RecordingSpec(
            f"games_teams_{season}_postseason1",
            "/games/teams",
            game_post,
            group_of=lambda r: key_of(r, "id"),
            groups=2,
        ),
    ]


def trim(payload: JSONValue, spec: RecordingSpec) -> JSONValue:
    """Return a small, varied sample of ``payload`` for use as a fixture.

    Bodies that are not lists of objects (``/info``) are kept whole. Records are
    kept or dropped by group; groups matching ``always_keep`` first, then one group
    per signature is taken, rarest signature
    first, then the earliest remaining groups fill up to ``spec.groups``. Original order holds.
    """
    if not isinstance(payload, list):
        return payload
    records = [item for item in payload if isinstance(item, dict)]
    grouped: dict[str, list[Record]] = {}
    for record in records:
        grouped.setdefault(spec.group_of(record), []).append(record)
    # Rarest signatures first, so a handful of odd records (a game with no
    # score) are kept even when the common varieties already fill the sample.
    by_signature: dict[str, list[str]] = {}
    for key, members in grouped.items():
        by_signature.setdefault(spec.signature_of(members[0]), []).append(key)
    rarest_first = sorted(by_signature.values(), key=len)
    chosen: list[str] = [
        key for key, members in grouped.items() if spec.always_keep(members[0])
    ][: spec.groups]
    for keys in rarest_first:
        if len(chosen) < spec.groups and keys[0] not in chosen:
            chosen.append(keys[0])
    for key in grouped:
        if len(chosen) >= spec.groups:
            break
        if key not in chosen:
            chosen.append(key)
    keep = set(chosen)
    kept: list[JSONValue] = [r for r in records if spec.group_of(r) in keep]
    return kept


@dataclass(slots=True)
class _FieldStats:
    """Running facts about one field path in a survey."""

    count: int = 0
    nulls: int = 0
    types: set[str] = field(default_factory=set)
    values: set[str] = field(default_factory=set)
    overflow: bool = False


def _type_name(value: JSONValue) -> str:
    """Return a JSON type name for ``value``."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    return "array" if isinstance(value, list) else "object"


def _walk(value: JSONValue, path: str, stats: dict[str, _FieldStats]) -> None:
    """Add ``value`` and everything under it to ``stats``."""
    entry = stats.setdefault(path, _FieldStats())
    entry.count += 1
    entry.types.add(_type_name(value))
    if value is None:
        entry.nulls += 1
    elif isinstance(value, dict):
        for key, child in value.items():
            _walk(child, f"{path}.{key}" if path else key, stats)
    elif isinstance(value, list):
        for child in value:
            _walk(child, f"{path}[]", stats)
    elif not entry.overflow and not isinstance(value, float):
        entry.values.add(str(value))
        if len(entry.values) > _MAX_DISTINCT_VALUES:
            entry.overflow = True
            entry.values.clear()


def survey(payload: JSONValue) -> dict[str, dict[str, object]]:
    """Describe every field path in ``payload``: types, nulls and short value lists.

    Value lists are only kept for fields with at most 12 distinct non-float
    values, which is what reveals enumerations such as ``status`` or
    ``classification``.
    """
    stats: dict[str, _FieldStats] = {}
    _walk(payload, "", stats)
    out: dict[str, dict[str, object]] = {}
    for path in sorted(stats):
        entry = stats[path]
        item: dict[str, object] = {
            "count": entry.count,
            "nulls": entry.nulls,
            "types": sorted(entry.types),
        }
        if entry.values:
            item["values"] = sorted(entry.values)
        # A top-level list is the norm, so its fields are shown without "[]." prefix.
        out[path.removeprefix("[].") or "(root)"] = item
    return out


@dataclass(frozen=True, slots=True)
class RecordedFile:
    """What one recorded request produced."""

    name: str
    endpoint: str
    params: dict[str, ParamValue]
    records_total: int
    records_kept: int


def record_all(
    client: ResponseSource,
    season: int,
    out_dir: Path,
    *,
    only: frozenset[str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    anonymizer: Anonymizer | None = None,
) -> list[RecordedFile]:
    """Request every spec for ``season`` and write fixtures plus a manifest.

    Args:
        client: The CFBD client (or any ``ResponseSource``).
        season: The season to record. A finished one gives final statuses and
            postseason data.
        out_dir: The fixtures folder. Existing recordings are overwritten.
        only: Record just these fixture names; the manifest keeps the entries
            of the rest.
        now: Clock for the manifest, injectable for tests.
        anonymizer: Rewrites every body into synthetic data before it is
            written. A fresh one is used when omitted; there is no way to write
            a raw body.

    Raises:
        CfbdRequestError: On the first failed request. Fixtures written before
            it are kept, so a re-run with ``only`` can finish the job.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / MANIFEST_NAME
    entries: dict[str, object] = {}
    if manifest_path.is_file():
        loaded = cast(
            "dict[str, dict[str, object]]",
            json.loads(manifest_path.read_text(encoding="utf-8")),
        )
        entries.update(loaded.get("files", {}))

    anonymize = anonymizer or Anonymizer()
    recorded: list[RecordedFile] = []
    for spec in build_specs(season):
        if only is not None and spec.name not in only:
            continue
        logger.info("Recording %s %s", spec.endpoint, dict(spec.params))
        body = client.get(spec.endpoint, spec.params)
        kept = anonymize.anonymize(spec.name, trim(body, spec))
        anonymize.assert_no_leaks(spec.name, kept)
        total = len(body) if isinstance(body, list) else 1
        size = len(kept) if isinstance(kept, list) else 1
        (out_dir / f"{spec.name}.json").write_text(
            json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        entries[spec.name] = {
            "endpoint": spec.endpoint,
            "params": dict(spec.params),
            "recorded_at": now().isoformat(timespec="seconds"),
            "records_total": total,
            "records_kept": size,
            "fields": anonymize.sanitize_survey(survey(body)),
        }
        recorded.append(
            RecordedFile(spec.name, spec.endpoint, dict(spec.params), total, size)
        )
    manifest = {"season": season, MARKER: True, "files": entries}
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return recorded


class AlreadyAnonymizedError(Exception):
    """The folder's manifest says its recordings are already synthetic."""


def anonymize_directory(
    directory: Path, anonymizer: Anonymizer | None = None
) -> list[str]:
    """Rewrite the recordings in ``directory`` into synthetic data, in place.

    For a folder recorded before the recorder anonymized (or by hand): each file
    named in the manifest is rewritten, the manifest's value lists are dropped
    and the manifest is marked. Files not in the manifest (hand-written
    examples) are left alone. Returns the names rewritten.

    Raises:
        AlreadyAnonymizedError: If the manifest is already marked, because a
            second pass would only scramble synthetic data again.
        FileNotFoundError: If the folder has no manifest.
    """
    manifest_path = directory / MANIFEST_NAME
    manifest = cast(
        "dict[str, object]", json.loads(manifest_path.read_text(encoding="utf-8"))
    )
    if manifest.get(MARKER):
        msg = f"{manifest_path} is already anonymized"
        raise AlreadyAnonymizedError(msg)
    anonymize = anonymizer or Anonymizer()
    files = cast("dict[str, dict[str, object]]", manifest["files"])
    # Teams first, so a team's alternate spellings map to the same invented team.
    names = sorted(files, key=lambda n: (kind_of(n) not in {"conferences", "teams"}, n))
    for name in names:
        path = directory / f"{name}.json"
        body = cast("JSONValue", json.loads(path.read_text(encoding="utf-8")))
        fixture = anonymize.anonymize(name, body)
        anonymize.assert_no_leaks(name, fixture)
        path.write_text(
            json.dumps(fixture, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        fields = cast("dict[str, dict[str, object]]", files[name].get("fields", {}))
        files[name]["fields"] = anonymize.sanitize_survey(fields)
    manifest[MARKER] = True
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return names
