# Notifications

Signed-in members get an in-app inbox at `/accounts/notifications/`. The bell in the header links to it and shows the unread count. Decisions are in [ADR 0014](adr/0014-notifications.md). There is no email: it works with no external service. Staff can also send alerts to chat or push services; see [Webhooks](webhooks.md).

## What you are told about

| Kind | Who | When |
| --- | --- | --- |
| Reply to your forum thread | Thread author | Someone else replies. |
| Comment on your model | Model owner, and the author being replied to | Someone else comments or replies. |
| Report of a comment | Model owner | A member reports a comment on their model. |
| Your model's games were graded | Model owner | After a grading run, one message per model with the pick count. |
| Your model missed a lock | Model owner | A lock sweep recorded games that locked without a pick. |
| Forum post reported | Staff | A member reports a post. The reporter is not told. |
| CFBD quota warning | Staff | The monthly budget reaches the warning or pause level; once per level per month. |
| Data sync failed | Staff | A sync run fails (a run staff cancelled does not count). |
| Data sync finished | Staff | A manual, backfill or re-derive run succeeds. Scheduled weekly and status runs only notify when `NOTIFY_SYNC_SCHEDULED_COMPLETIONS` is on (off by default). The message gives rows written, API calls and data quality findings. |
| Worker tasks marked failed | Staff | The stale-task sweep marks tasks failed because their worker died. |

You are never notified of your own action.

## Using the inbox

- **Open** marks a notification read and goes to the page it is about. Without a link the button just marks it read.
- **Mark all read**, **Delete** and **Delete all** act only on your own notifications. Another member's notification answers 404, even to staff.
- **Delete all** removes what the current filter lists, read and unread: everything on **All**, only member notifications on **Member**, only staff alerts on **Staff**. It asks you to confirm and shows the count. A notification that arrives after the page loaded is kept.
- Each notification is labelled **Staff** (the kinds marked Staff above, `STAFF_ONLY_KINDS`) or **Member**. Staff alerts also have a warning-coloured left edge.
- The **All**, **Member** and **Staff** filter shows a count for each and stays on as you page, open or delete. The filter is in the address (`?show=staff`).
- **Settings** (`/accounts/notifications/settings/`) switches each kind on or off. Everything is on by default. Staff-only kinds are shown to staff only.

## Retention

Read notifications are deleted after `NOTIFICATION_RETENTION_DAYS` days (default 90, a [runtime setting](runtime-settings.md)) by the daily `accounts.prune_notifications` job. Unread ones are kept.

## For developers

Call `accounts.services.notifications.notify(user, kind, title=..., body=..., link=..., dedupe_key=...)` from the code that causes the event, or `notify_staff(...)` for every active staff member. Add the kind to `NotificationKind` (and to `STAFF_ONLY_KINDS` if it is for staff) and a migration for the choices.

- `link` must be a path on this site, for example from `reverse(...)`. Anything else is dropped.
- Use a `dedupe_key` when the condition can repeat, so a member is told once.
- `notify` never raises on a storage failure, so it is safe inside another action.
- Never put secrets, tokens or the CFBD key in a title or body.
