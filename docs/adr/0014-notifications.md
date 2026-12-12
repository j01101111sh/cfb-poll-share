# 0014. In-app notifications

- Status: Accepted
- Date: 2026-12-12
- Issue: #545
- Deciders: `j01101111sh`

## Context

Several features need to tell a member something: a reply in the forum, a comment on a model, graded picks, a missed lock, and, for staff, a failed sync or a quota warning. Without a shared layer each feature would build its own inbox. Outgoing webhooks (#499) will want to send the same events elsewhere. The app is self-hosted for a small group, so the design must need no external service. Josh decided email is out of scope.

## Options considered

### Where emitters hand off

- A. Django signals for every event. Decouples emitters, but hides who sends what and makes tests indirect.
- B. One service function, `notify(user, kind, ...)`, called directly by the code that causes the event. Easy to read and test, and a later channel plugs in behind it.

### Preferences

- A. Opt-in per kind. Members would miss things they expect.
- B. Everything on, a member switches kinds off. A row is stored only for an override.

## Decision

- Option B for both. `accounts.services.notifications.notify` is the only entry point. It checks that the account is active, that a staff-only kind goes only to staff, and that the member has not turned the kind off. `notify_staff` sends to every active staff member.
- Storage: `accounts.Notification` (recipient, kind, title, body, a local path as link, optional `dedupe_key`, created and read times) and `accounts.NotificationPreference` (member, kind, enabled). A partial unique constraint on `(recipient, dedupe_key)` lets a recurring condition, such as a quota warning, tell a member once.
- The kinds are a closed enum, `NotificationKind`. Staff-only kinds are listed beside it and are never shown in a regular member's settings.
- A failure to store a notification is logged and swallowed, so a notification can never break the action that caused it.
- Links are paths on this site only. Anything else is stored as no link.
- Retention: read notifications are deleted after `NOTIFICATION_RETENTION_DAYS` (default 90) by a daily task. Unread ones are kept.
- In-app is the only channel today. Webhooks (#499) should be a second channel behind `notify`, staff-configured and instance-wide (decided by Josh), so no emitter changes when they land.

## Consequences

- Easy: one place decides who is notified; emitters are one call; no new dependencies or services.
- Harder: no email or push, so a member sees a notification only when they visit the site. There is no live update; the bell count refreshes on each page load.
- Follow-ups: the webhook channel (#499), and wiring new emitters as features land.

## Validation

Tests cover each rule in `notify` (inactive account, staff-only kinds, preferences, dedupe, unsafe links), that members only see and change their own notifications (anonymous, member, other member, staff), the preferences page, retention, and each emitter.
