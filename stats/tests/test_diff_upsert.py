"""Tests for the diffed upsert helper."""

import pytest

from stats.models import Conference
from stats.services.diff_upsert import UpsertCounts, diff_upsert, unique_by_key
from stats.services.sync_log import resource_scope
from stats.tests.factories import ConferenceFactory

pytestmark = pytest.mark.django_db

FIELDS = ["name", "short_name", "abbreviation", "classification"]


def _conference(cfbd_id: int, name: str) -> Conference:
    """Build an unsaved conference."""
    return Conference(cfbd_id=cfbd_id, name=name, classification="fbs")


def test_empty_input_writes_nothing() -> None:
    """No incoming rows means no work and zero counts."""
    counts = diff_upsert(
        Conference.objects.all(), [], key_fields=["cfbd_id"], update_fields=FIELDS
    )
    assert counts == UpsertCounts()


def test_inserts_updates_and_skips_unchanged() -> None:
    """New rows insert, changed rows update, identical rows are left alone."""
    same = ConferenceFactory.create(
        cfbd_id=1, name="Same", short_name="", abbreviation=""
    )
    ConferenceFactory.create(cfbd_id=2, name="Old")
    incoming = [
        Conference(
            cfbd_id=same.cfbd_id,
            name="Same",
            short_name="",
            abbreviation="",
            classification=same.classification,
        ),
        _conference(2, "New name"),
        _conference(3, "Brand new"),
    ]
    counts = diff_upsert(
        Conference.objects.all(), incoming, key_fields=["cfbd_id"], update_fields=FIELDS
    )
    assert (counts.inserted, counts.updated, counts.unchanged) == (1, 1, 1)
    assert counts.written == 2
    assert Conference.objects.get(cfbd_id=2).name == "New name"
    assert Conference.objects.count() == 3


def test_unchanged_rows_keep_their_row_version(
    django_assert_num_queries: object,
) -> None:
    """A resync of identical data does not rewrite rows (xmin stays the same)."""
    from django.db import connection

    ConferenceFactory.create(cfbd_id=1, name="A", short_name="", abbreviation="")
    incoming = [
        Conference(
            cfbd_id=1, name="A", short_name="", abbreviation="", classification="fbs"
        )
    ]

    def xmin() -> str:
        """Return the row's system transaction id."""
        with connection.cursor() as cursor:
            cursor.execute("select xmin::text from stats_conference where cfbd_id = 1")
            return str(cursor.fetchone()[0])

    before = xmin()
    diff_upsert(
        Conference.objects.all(), incoming, key_fields=["cfbd_id"], update_fields=FIELDS
    )
    assert xmin() == before


def test_unique_by_key_keeps_the_first_duplicate() -> None:
    """Later rows with a repeated key are dropped."""
    rows = [_conference(1, "First"), _conference(1, "Second"), _conference(2, "Other")]
    assert [row.name for row in unique_by_key(rows, ["cfbd_id"])] == ["First", "Other"]


def test_upsert_log_names_the_scope_when_one_is_set(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Inside a resource scope the upsert line says which season and resource."""
    caplog.set_level("INFO")
    with resource_scope(2023, "conferences"):
        diff_upsert(
            Conference.objects.all(),
            [_conference(1, "A")],
            key_fields=["cfbd_id"],
            update_fields=FIELDS,
        )
    diff_upsert(
        Conference.objects.all(),
        [_conference(1, "A")],
        key_fields=["cfbd_id"],
        update_fields=FIELDS,
    )
    assert caplog.messages == [
        "Conference upsert: 1 inserted, 0 updated, 0 unchanged [season 2023, conferences]",
        "Conference upsert: 0 inserted, 0 updated, 1 unchanged",
    ]


def test_counts_name_the_rows_written() -> None:
    """``changed`` holds the inserted and updated instances only."""
    ConferenceFactory.create(cfbd_id=2, name="Old")
    incoming = [_conference(1, "New"), _conference(2, "Renamed")]
    counts = diff_upsert(
        Conference.objects.all(), incoming, key_fields=["cfbd_id"], update_fields=FIELDS
    )
    assert counts.changed == (incoming[0], incoming[1])
