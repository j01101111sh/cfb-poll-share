# Webhooks

Staff can post ops alerts and weekend recaps to Discord, Slack, ntfy or any URL that takes JSON. No mail server is needed. Decisions are in [ADR 0015](adr/0015-outgoing-webhooks.md). Webhooks are instance-wide and only staff see or change them, at `/ops/webhooks/` (linked from the operations page).

## What is sent

| Event | When |
| --- | --- |
| CFBD quota warning | The monthly budget reaches the warning or pause level. |
| Data sync failed | A sync run fails. |
| Data sync finished | A manual, backfill or re-derive run succeeds (scheduled runs only with `NOTIFY_SYNC_SCHEDULED_COMPLETIONS`). |
| Worker tasks marked failed | The stale-task sweep marks tasks failed. |
| Saturday lock recap | Saturday 18:00 Eastern: picks locked in the last day and locks missed. |
| Sunday grading recap | Sunday 12:00 Eastern: how many picks of the last three days were right, and the best public model. |

An endpoint with no event ticked gets every event. Recaps name only models that are public on this instance, and are skipped when there is nothing to say. Forum reports and other member text are never sent.

## Adding an endpoint

1. Open `/ops/webhooks/` and choose **Add an endpoint**.
2. Pick the service and paste the URL: a Discord or Slack webhook URL, or an ntfy topic URL such as `https://ntfy.sh/your-topic`. Use **Generic JSON** for anything else.
3. Optionally add a secret. Generic JSON messages are signed with it (`X-Signature-256: sha256=<HMAC-SHA256 of the body>`); for ntfy it is sent as the access token.
4. Choose **Send test** to check it.

The URL and secret are stored encrypted with `FIELD_ENCRYPTION_KEY` and are never shown again; the page shows the host only. To change them, enter new values. If you lose the key, re-enter them.

## Safety

- https only. Addresses on a private network or loopback (such as a home ntfy server) are refused unless you tick **Allow a private or loopback address** for that endpoint, which also allows plain http.
- Link-local addresses (the cloud metadata address), unspecified and multicast addresses are always refused. The address is checked when you save and again on every send, and the message goes to the checked address.
- Redirects are not followed. A password in the URL is refused.
- The URL, the secret and response bodies are never logged or stored. A delivery records only a status such as `HTTP 500` or an error class name.

## Delivery and retries

Each message is a recorded delivery sent by a background task. A 429, a 5xx or a network error is retried after 1, 5 and 30 minutes (four attempts), by the `accounts.retry_webhooks` job every five minutes; other errors, such as a 404, are final. The last deliveries show on each endpoint's edit page. Finished deliveries are deleted with read notifications after `NOTIFICATION_RETENTION_DAYS`.

## For developers

Send a staff alert with `notify_staff(kind, ...)` and add the same value to `WebhookEvent` to make it available to webhooks. Send anything else with `accounts.services.webhooks.dispatch(event, title=..., body=..., link=..., dedupe_key=...)`. `link` is a path on this site. Add a provider by extending `WebhookProvider` and `webhook_payloads.build`.
