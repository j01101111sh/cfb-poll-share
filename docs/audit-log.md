# Model audit log

E8-09. `predictions.ModelAuditEvent` is an append-only record of what happened
to each predictive model, so anyone can check its record was earned.

| Kind | Written when |
| --- | --- |
| `classified` | A ranking is made predictive (`services/classify.py`) |
| `forked` | A locked model is forked; `related_model` is the parent |
| `locked` | The model's first lock (`services/lock.py`), once |
| `missed_lock` | The sweep records a `MissedLock` |
| `pick_voided` | A schedule change voids a pick (E8-06); `detail.reason` says why |
| `relocked` | A voided game is picked again (`lock_number` in `detail`) |
| `regraded` | A corrected final score re-grades the model's result (E9-02) |

Events are written through `services/audit.record_event`, inside the same
transaction as the change. `occurred_at` is when the row was written. The actor
is stored as a plain id so deleting a user never rewrites a row.

## Append-only

- `save()` on a saved row, `delete()`, and queryset `update()`/`delete()` raise
  `AuditLogImmutableError`.
- The admin has no add, change or delete permission.
- A PostgreSQL trigger (in `predictions/0001_initial`) rejects any `UPDATE` or `DELETE`, even
  raw SQL. (`TRUNCATE` is not blocked; it is only for test cleanup.)

## Scorecard claim

The model page's Activity tab shows "All picks locked before kickoff" when
`all_picks_locked_before_kickoff` holds: the log has a `locked` event, the model
has at least one live pick, and no live pick was made at or after its game's
kickoff (or has no kickoff time). Voided picks are not counted: each is on the
record as `pick_voided`.
