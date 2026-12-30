"""Write only new or changed rows, as ADR 0005 requires.

A blind ``bulk_create(update_conflicts=True)`` rewrites every row it is given,
even when nothing changed. This helper reads the rows already stored for the
scope, compares, and upserts the difference.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from django.db import models

from stats.services.sync_log import current_scope

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class UpsertCounts:
    """How many rows a diffed upsert inserted, updated and left alone."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    # The instances inserted or updated, for callers that need to know which.
    changed: tuple[models.Model, ...] = field(default=(), compare=False, repr=False)

    @property
    def written(self) -> int:
        """Return the rows actually written."""
        return self.inserted + self.updated


def diff_upsert[M: models.Model](
    existing: models.QuerySet[M],
    incoming: Sequence[M],
    *,
    key_fields: Sequence[str],
    update_fields: Sequence[str],
) -> UpsertCounts:
    """Upsert the ``incoming`` rows that are new or differ from ``existing``.

    Args:
        existing: Every stored row that could collide with ``incoming``.
        incoming: Unsaved instances built from the source data.
        key_fields: The natural key, as model field names.
        update_fields: Fields overwritten when a row changed.
    """
    if not incoming:
        return UpsertCounts()
    model = type(incoming[0])
    meta = model._meta
    attname = {field.name: field.attname for field in meta.concrete_fields}
    key_attrs = [attname[name] for name in key_fields]
    value_attrs = [attname[name] for name in update_fields]

    def key_of(row: M) -> tuple[object, ...]:
        """Return the natural key of ``row``."""
        return tuple(getattr(row, attr) for attr in key_attrs)

    def values_of(row: M) -> tuple[object, ...]:
        """Return the updatable values of ``row``."""
        return tuple(getattr(row, attr) for attr in value_attrs)

    stored = {key_of(row): values_of(row) for row in existing}
    inserted: list[M] = []
    updated: list[M] = []
    for row in incoming:
        previous = stored.get(key_of(row))
        if previous is None:
            inserted.append(row)
        elif previous != values_of(row):
            updated.append(row)
    changed = inserted + updated
    if changed:
        model.objects.bulk_create(
            changed,
            update_conflicts=True,
            unique_fields=list(key_fields),
            update_fields=list(update_fields),
        )
    counts = UpsertCounts(
        inserted=len(inserted),
        updated=len(updated),
        unchanged=len(incoming) - len(changed),
        changed=tuple(changed),
    )
    scope = current_scope()
    logger.info(
        "%s upsert: %d inserted, %d updated, %d unchanged%s",
        model.__name__,
        counts.inserted,
        counts.updated,
        counts.unchanged,
        f" [{scope}]" if scope else "",
    )
    return counts


def unique_by_key[M: models.Model](
    rows: Iterable[M], key_attrs: Sequence[str]
) -> list[M]:
    """Drop later rows that repeat an earlier row's key, keeping order."""
    seen: set[tuple[object, ...]] = set()
    kept: list[M] = []
    for row in rows:
        key = tuple(getattr(row, attr) for attr in key_attrs)
        if key not in seen:
            seen.add(key)
            kept.append(row)
    return kept
