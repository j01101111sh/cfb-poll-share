"""Seed ``StatDefinition`` rows from the versioned definitions file."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from django.db import transaction

from stats.models import StatDefinition
from stats.services.stat_definition_specs import (
    StatDefinitionSpec,
    load_specs,
)

logger = logging.getLogger(__name__)

# Every column the file controls. ``key`` is the natural key, so it is not here.
_UPDATE_FIELDS: tuple[str, ...] = tuple(
    name for name in StatDefinitionSpec.__dataclass_fields__ if name != "key"
)


@dataclass(frozen=True, slots=True)
class SeedResult:
    """How many rows a seed run created, changed and left alone."""

    created: int
    updated: int
    unchanged: int

    @property
    def written(self) -> int:
        """Return how many rows the run wrote."""
        return self.created + self.updated


def _differs(row: StatDefinition, spec: StatDefinitionSpec) -> bool:
    """Return whether any file-controlled column of ``row`` differs from ``spec``."""
    wanted = spec.model_fields()
    return any(getattr(row, name) != wanted[name] for name in _UPDATE_FIELDS)


def seed_stat_definitions(
    specs: Sequence[StatDefinitionSpec] | None = None,
) -> SeedResult:
    """Upsert the stat definitions by ``key``, writing only what changed.

    Safe to run on every container start: a second run with the same file
    writes nothing (ADR 0005, diff then upsert). Rows whose key is no longer in
    the file are kept, because stat facts and rankings point at them.

    Args:
        specs: The definitions to seed; the versioned file's by default.

    Returns:
        The counts of created, updated and unchanged rows.
    """
    wanted = list(load_specs() if specs is None else specs)
    with transaction.atomic():
        existing = {
            row.key: row
            for row in StatDefinition.objects.filter(key__in=[s.key for s in wanted])
        }
        to_write: list[StatDefinition] = []
        created = 0
        for spec in wanted:
            row = existing.get(spec.key)
            if row is None:
                created += 1
            elif not _differs(row, spec):
                continue
            to_write.append(StatDefinition(**spec.model_fields()))
        if to_write:
            # An upsert, so a container that starts at the same moment cannot
            # fail on the unique key.
            StatDefinition.objects.bulk_create(
                to_write,
                update_conflicts=True,
                unique_fields=["key"],
                update_fields=list(_UPDATE_FIELDS),
                batch_size=1000,
            )
    result = SeedResult(
        created=created,
        updated=len(to_write) - created,
        unchanged=len(wanted) - len(to_write),
    )
    logger.info(
        "Stat definitions: %d created, %d updated, %d unchanged",
        result.created,
        result.updated,
        result.unchanged,
    )
    return result
