# Error reporting

Error reporting is off. Nothing leaves your server unless you set `SENTRY_DSN`
to a [Sentry](https://sentry.io) (or compatible, such as GlitchTip) project DSN
and restart. Every role (web, worker, scheduler) then reports unhandled
exceptions and `logger.error` calls.

## What is sent

- The exception type and message, the stack trace (code only), and the app
  version and environment (`production` or `development`).

## What is never sent

- Request URLs, query strings, headers, cookies and bodies.
- User details (username, email, IP address), and the host name.
- Local variables from stack frames.
- Traces, profiles and session replays. Only errors are sent.
- Secrets: every remaining string passes through the log redaction filter
  (`core/log/redaction.py`), so the CFBD key, `SECRET_KEY`, the `SENTRY_DSN`
  itself, invite and setup tokens, and passwords are masked as `[REDACTED]`.

The scrubbing lives in `config/error_reporting.py`. Exception messages are
free text, so avoid putting personal data in them.

## Turning it off

Unset `SENTRY_DSN` and restart.
