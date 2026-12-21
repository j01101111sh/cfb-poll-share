# Admin site

The Django admin is a viewer first. Every model's admin is read-only (no Add, no
Edit) for everyone, superusers included, because most rows are derived by syncs,
grading or the site's own services, and a hand edit can break integrity rules
(locked models, graded results, ballots, secrets).

Deleting is unchanged. A model that staff could delete before still can; the
append-only logs and grading records still cannot.

## Writable exceptions

| Model | What staff can do | Why |
| --- | --- | --- |
| Site setting | Add and edit runtime settings | Settings live in the database; secrets go through `set_secret`. |
| User | Edit accounts, run activate, deactivate and reset-link actions | Account management. |
| Forum category | Add, rename, reorder | Staff curate categories. |
| Forum post | Hide or unhide only | Moderation. |
| Forum thread | Lock, hide only | Moderation. |
| Model comment | Hide or unhide only | Moderation; posting goes through the rate-limited comment service. |

## Adding an admin

Subclass `core.admin.ReadOnlyModelAdmin` and set `allow_delete = True` only where
delete should be possible. To allow edits, subclass `WritableModelAdmin` (or
`LimitedEditModelAdmin` with `editable_fields`) and set `writable_reason`.
`core/tests/test_admin_registry.py` fails if an admin is neither read-only nor
has a reason, and it pins the list of writable models above.
