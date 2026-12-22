# Security settings

What the app hardens, what is left to the host, and which `check --deploy`
messages are expected. CSP is in [csp.md](csp.md); host, cookie and proxy
settings that follow from `APP_BASE_URL` are in [base-url.md](base-url.md).

## Response headers

Always on, and spelled out in `config/settings/base.py` so a change in
Django's defaults cannot loosen them:

| Header                         | Value         | Setting                              |
| ------------------------------ | ------------- | ------------------------------------ |
| `Referrer-Policy`              | `same-origin` | `SECURE_REFERRER_POLICY`             |
| `X-Content-Type-Options`       | `nosniff`     | `SECURE_CONTENT_TYPE_NOSNIFF`        |
| `Cross-Origin-Opener-Policy`   | `same-origin` | `SECURE_CROSS_ORIGIN_OPENER_POLICY`  |

## Admin path

The admin is served at `ADMIN_URL_PATH` (default `admin/`). Set something
unguessable, such as `manage-7f3k/`, to keep scanners off the login form. It
is a nuisance filter, not access control: the admin still needs a strong
password. Letters, digits, hyphens, underscores and `/` between segments are
accepted; anything else stops startup.

## Passwords

All four Django validators are on. The minimum length is 12 characters.

## Exports

CSV and JSON exports need a signed-in account and are rate limited per member
(`EXPORT_MAX_PER_USER` per `EXPORT_WINDOW_MINUTES`), because the CollegeFootballData
terms forbid publishing or bulk sharing of its data. CSV cells that could run as
spreadsheet formulas are escaped. See `docs/exports.md`.

## Open signup

`REGISTRATION_MODE=open` lets anyone create accounts. Each client IP may create
`SIGNUP_MAX_PER_IP` accounts (5) per `SIGNUP_WINDOW_MINUTES` (60), then gets a
429 until the window ends. This slows a script; it does not stop a determined
one with many addresses, and there is no email verification or captcha. **For a
host on the public internet, use `invite_only`** and hand out invites. If you
do open signup, set `TRUSTED_PROXY_HOPS` so the limit sees real client
addresses. Details: [accounts.md](accounts.md#signup-rate-limit).

## HTTPS options

With an `https` `APP_BASE_URL`, these are off until you turn them on. Each
needs HTTPS to be known to work first, and the HSTS ones are hard to undo.

| Variable                          | Needs                          | Use when                                              |
| --------------------------------- | ------------------------------ | ----------------------------------------------------- |
| `SECURE_HSTS_SECONDS`             | `https` base URL               | HTTPS works; start with `3600`, then raise it         |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS`  | `SECURE_HSTS_SECONDS`          | every subdomain of the host serves HTTPS              |
| `SECURE_HSTS_PRELOAD`             | the two above                  | you mean to submit the host to the browser preload list |
| `SECURE_SSL_REDIRECT`             | `https` base URL               | the proxy does not already redirect HTTP to HTTPS     |

Contradictory combinations (for example preload without HSTS, or the redirect
on an `http` site, which would redirect forever) fail at startup. The
`/healthz` and `/readyz` probes answer before the redirect, so container
health checks keep working over plain HTTP.

## `check --deploy`

CI runs `manage.py check --deploy --fail-level WARNING` on the production
settings with every HTTPS option above on, and it must report nothing. No check
is silenced in settings (`SILENCED_SYSTEM_CHECKS` stays empty). What you see
locally depends on how you deploy:

| Deployment                          | Expected messages                                                                 |
| ----------------------------------- | --------------------------------------------------------------------------------- |
| `https`, every option on            | none                                                                              |
| `https`, defaults                   | `W004` (HSTS off), `W008` (no redirect). Your choice; see the table above.        |
| `http` on a LAN or `localhost`      | `W004`, `W008`, `W012`, `W016`. These cannot apply: without HTTPS there is nothing to redirect, no HSTS to send, and secure-only cookies would never be sent, so nobody could log in. |

The production settings use the SMTP mail backend because the console backend
fails `check --deploy` (`mail.E001`). Nothing sends mail yet; the first
feature that does adds the connection settings.

## Dependency audit

The `security` CI job also runs:

- `pip-audit` on `uv export --no-dev --no-default-groups` of `uv.lock`, so it checks exactly the
  versions the image installs.
- `npm audit --omit=dev` on `package-lock.json`.

Dependabot (`.github/dependabot.yml`) opens a weekly PR per ecosystem (uv, npm,
GitHub Actions, Docker, dev containers, pre-commit hooks). Minor and patch updates are grouped; majors come
separately. A failing audit means a known advisory affects a runtime
dependency: update it, or if no fix exists, record why it does not apply in the
PR that merges with the finding.

Ignored advisories (`--ignore-vuln` in `.github/workflows/ci.yml`):

- `GHSA-rr9w-vmjp-9cg9` (Pillow 13.0.0): integer divide or modulo in `ImageMath` can crash the
  process. No fixed release yet, and the app does not use `ImageMath`. Remove the ignore when
  Pillow ships a fix.

Run both locally:

```sh
uv export --frozen --no-dev --no-default-groups --no-emit-project --format requirements-txt -o /tmp/req.txt
uv tool run pip-audit --requirement /tmp/req.txt --no-deps --disable-pip
npm audit --omit=dev
```
