# 0015. Outgoing webhooks

- Status: Proposed
- Date: 2026-12-12
- Issue: #499
- Deciders: `j01101111sh`

## Context

A self-hosted instance often has no mail server, but its staff already use Discord, Slack or ntfy. Ops alerts (a quota warning, a failed sync, stuck workers) and weekend recaps are worth pushing there. ADR 0014 made `notify_staff` the one place staff alerts pass through and said webhooks should be a second channel behind it, staff-configured and instance-wide.

A webhook URL can be a secret (a Discord or Slack URL is the credential), and a server that posts to a URL typed by a person can be aimed at its own network.

## Options considered

### Where the URL is checked

- A. Check once when staff save it. A DNS answer can change afterwards (rebinding).
- B. Check on save and again on every send, and connect to the address that was checked.

### Who may receive what

- A. Any `NotificationKind`. A forum report holds member text, so it would leave the instance.
- B. A closed list of events: the three ops alerts and two recaps.

### Retries

- A. A task that sleeps and retries. Holds a worker.
- B. Record each delivery with the next attempt time; a five-minute job sends what is due.

## Decision

- Option B for all three.
- `accounts.WebhookEndpoint` (name, provider, encrypted URL, optional encrypted secret, subscribed events, `allow_private`, enabled) and `accounts.WebhookDelivery` (the message, status, attempts, next attempt time, a short error). Staff manage them at `/ops/webhooks/`; nobody else can see the pages.
- URL and secret are Fernet tokens (`core.services.secret_values`) and are never displayed, logged or put in an error. The pages show the host only. httpx's request log is muted while a webhook is in flight because it prints the URL.
- `WebhookEvent`: `quota_warning`, `sync_failed`, `stale_tasks`, `lock_recap`, `grading_recap`. The first three reuse the values of the staff-only notification kinds, so `notify_staff` dispatches them with no emitter change. Other kinds (the forum report) never leave the instance.
- SSRF: https only; private, loopback and CGNAT addresses need `allow_private` on that endpoint; link-local (cloud metadata), unspecified and multicast are never allowed; redirects are not followed; credentials in the URL are refused.
- Providers: Discord and Slack (JSON text), ntfy (headers and a plain body, optional bearer token) and generic JSON signed with `X-Signature-256` (HMAC-SHA256) when a secret is set.
- A 429, a 5xx or a network error is retried after 1, 5 and 30 minutes (four attempts in all); any other 4xx is final. A dedupe key tells an endpoint once.
- Recaps run on Saturday 18:00 and Sunday 12:00 Eastern, name only models that are public on the instance, and send nothing when there is nothing to report.
- Finished deliveries are pruned with the notifications retention setting.

## Consequences

- Easy: new alerts reach chat with no emitter change; a self-hosted ntfy works with one checkbox.
- Harder: the check at send time resolves DNS on every delivery, and an endpoint on a name that stops resolving fails until fixed. Losing `FIELD_ENCRYPTION_KEY` makes endpoints unusable and they must be re-entered.
- Follow-ups: poll summaries and other recaps are new `WebhookEvent` values.

## Validation

Tests cover each address class the guard refuses, send-time re-checks, payloads per provider, retry timing, that secrets and URLs never reach logs, pages or errors, the permission matrix (anonymous, member, staff), dedupe, and the recaps.
