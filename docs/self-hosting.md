# Self-hosting guide

Run your own copy for yourself and your friends. You need a machine with
Docker and Docker Compose 2.23.1 or newer (a Raspberry Pi 4, a NAS, a small VPS
or an old laptop is plenty). You do not need to know Django or Python.

The app pulls college football data from CollegeFootballData (CFBD) into its
own PostgreSQL database, so pages never call CFBD while you browse.

## Quickstart

1. **Make a directory and fetch the stack file.**

   ```sh
   mkdir cfb && cd cfb
   curl -fsSLO https://raw.githubusercontent.com/j01101111sh/cfb-poll-share/main/compose.yaml
   ```

   `compose.yaml` is the only file you need. It starts the web server, a
   background worker, a scheduler, PostgreSQL and Redis from one image.

2. **Write a `.env` file** beside it. `APP_BASE_URL` is the address people will
   type in their browser. For a first try on the same machine:

   ```sh
   echo 'APP_BASE_URL=http://localhost:8000' > .env
   ```

   To reach the app from other devices, use the address from the
   [recipes](#reaching-it-from-other-devices) below instead. Pick your own
   database password too (letters and digits only):

   ```sh
   echo 'POSTGRES_PASSWORD=pick-something-long' >> .env
   ```

   Every other setting is listed in the
   [configuration reference](configuration.md).

   Set it before the first start: PostgreSQL reads it only when it creates the
   database.

3. **Start it.**

   ```sh
   docker compose pull
   docker compose up -d
   ```

   The first start downloads the images, creates the database, applies
   migrations and generates the app's secret keys into the `app-data` volume.
   Check that everything is healthy:

   ```sh
   docker compose ps
   curl http://localhost:8000/readyz
   ```

   `/readyz` answers 200 once the database, cache, migrations and worker are all
   up (see [health.md](health.md)).

4. **Claim the admin account.** Until an admin exists, every page redirects to
   `/setup/`. The page asks for a one-time setup token. Print it:

   ```sh
   docker compose exec web cat /data/setup_token
   ```

   Open `http://localhost:8000/setup/` (use your `APP_BASE_URL`), paste the
   token, choose a username and a password. You are signed in as the admin, and
   the setup page is gone for good. The token is also printed in
   `docker compose logs web`. If you would rather skip the page, set
   `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` before the first start, then
   remove `ADMIN_PASSWORD` afterwards (see [accounts.md](accounts.md)).

5. **Add your CFBD key** (next section) so the app has data to show.

## Getting a CFBD key

1. Sign up at [collegefootballdata.com](https://collegefootballdata.com/key) for
   a free API key. It arrives by email.
2. Give it to the app, either way:
   - In the app's admin (`/admin/`) open *Core → Site settings*, choose
     *Manage the CFBD API key*, paste the key and use *Test key*. The key is
     stored encrypted with the generated `field_encryption_key`.
   - Or put `CFBD_API_KEY=...` in `.env` and run `docker compose up -d` again.
     A key in `.env` wins over the admin and cannot be changed there.

Within about five minutes of the key appearing, the app loads the current
season by itself. Watch it at `/ops/` (staff only).

### What the free tier covers

The free tier allows **1,000 calls a month**. The app spends them in a few
places and fences each one:

- **First load:** about 7 calls for the current season (under 1% of the month).
  `CFBD_BACKFILL_SEASONS` (default 1) sets how many seasons the first sync
  loads, and each extra season costs about 7 more. See
  [first-sync.md](first-sync.md).
- **Older seasons** are opt-in. The backfill prices them first, asks you to
  confirm, and never touches the reserve. Use *Ops → Sync* in the app or
  `docker compose exec web python manage.py cfbd_backfill --seasons 2022-2025 --dry-run`
  to see the cost before spending anything. See [backfill.md](backfill.md).
- **Scheduled syncs** run weekly, plus a game-day status sync every
  `SYNC_STATUS_INTERVAL_MINUTES` (30 by default). A busy in-season month uses
  roughly a quarter to a third of the allowance; the off-season uses a few
  dozen calls. See [weekly-sync.md](weekly-sync.md).
- **The guard:** the app counts every call and compares it with what CFBD
  reports. At 80% used it warns; at 95% it pauses everything that is not needed
  for locking and grading picks, keeping the rest as a reserve. The quota panel
  on `/ops/` shows usage and a month-end projection. See
  [quota-monitoring.md](quota-monitoring.md).

Browsing the site never calls CFBD. To stop all scheduled calls, set
`SYNC_ENABLED=false`.

## Reaching it from other devices

`APP_BASE_URL` must be exactly what people type, scheme and port included. It
sets the allowed hosts, CSRF origins and cookie security, so a wrong value
shows up as a "Bad Request (400)" or a CSRF failure at sign-in. The details
are in [base-url.md](base-url.md). After changing it, run
`docker compose up -d` so the containers pick it up.

### Localhost

The default. Nothing to set:

```
APP_BASE_URL=http://localhost:8000
```

### A LAN IP

Give the machine a fixed address on your router, then:

```
APP_BASE_URL=http://192.168.1.20:8000
EXTRA_ALLOWED_HOSTS=nas.local
```

`EXTRA_ALLOWED_HOSTS` is optional and lets people use the machine's name too.
It is plain HTTP, so use it only on a network you trust. Mixing schemes does
not work: an `https` base URL makes cookies secure, so the same site over
`http` cannot sign in.

### Tailscale

Tailscale gives each device a private HTTPS name. Keep the app on localhost and
let Tailscale publish it inside your tailnet:

```sh
tailscale serve --bg 8000
```

Then set the name `tailscale serve` prints:

```
APP_BASE_URL=https://cfb.your-tailnet.ts.net
```

Friends join your tailnet (or you share the machine with them). Tailscale
terminates TLS and sets `X-Forwarded-Proto`, which the app trusts. Do not use
`tailscale funnel` unless you want the app on the public internet.

### Caddy, nginx and Traefik

For a public name with HTTPS, put a reverse proxy in front. The proxy must
**replace** `X-Forwarded-Proto` rather than pass along the client's value, or
anyone can claim HTTPS. Set the base URL to the public address:

```
APP_BASE_URL=https://stats.example.com
TRUSTED_PROXY_HOPS=1
```

`TRUSTED_PROXY_HOPS` is the number of proxies in front. Without it every visitor
shares the proxy's IP and its sign-in and signup limits.

If the proxy runs on the same host, stop publishing the app on every interface.
Add a `compose.override.yaml` beside `compose.yaml`; Compose reads it
automatically:

```yaml
services:
  web:
    ports: !override
      - 127.0.0.1:8000:8000
```

**Caddy** (`Caddyfile`; it gets the certificate itself):

```
stats.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

**nginx** (inside your `server` block that already handles TLS):

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
}
```

**Traefik** (labels on the `web` service in `compose.override.yaml`, with
Traefik on the same Docker network and an `https` entry point and resolver you
have already defined; the names `websecure` and `letsencrypt` are yours):

```yaml
services:
  web:
    labels:
      traefik.enable: "true"
      traefik.http.routers.cfb.rule: Host(`stats.example.com`)
      traefik.http.routers.cfb.entrypoints: websecure
      traefik.http.routers.cfb.tls.certresolver: letsencrypt
      traefik.http.services.cfb.loadbalancer.server.port: "8000"
```

Once HTTPS works you may turn on HSTS with `SECURE_HSTS_SECONDS`. It is hard to
undo, so read [security.md](security.md) first. The sub-path form
(`https://example.com/cfb/`) is not supported.

## Inviting friends

By default only people you invite can join (`REGISTRATION_MODE=invite_only`).

1. Sign in as the admin and open `/accounts/invites/`.
2. Create an invite and copy the link. Give it to one person over a channel you
   trust. A link works for its allowed number of uses (or without limit, if you chose that), then stops; you can revoke it
   any time from the same page.
3. They open the link, pick a username and password, and are signed in.

If someone forgets their password, open *Users* in the admin, tick them and run
*Create a password reset link*, then pass them the link. Email resets switch on
only if you set `EMAIL_URL` (see [accounts.md](accounts.md)).

### Registration modes

Set `REGISTRATION_MODE` in `.env`, or change it in the admin under
*Core → Site settings* (it applies on the next request):

| Mode | Who can join |
| --- | --- |
| `invite_only` (default) | Only people with an invite link. |
| `open` | Anyone who can reach the site, from `/accounts/signup/`. Rate limited per IP, with no email verification. |
| `disabled` | Nobody new, and existing invites stop working. |

For a site reachable from the internet, keep `invite_only`.

## Backups

Backups are your responsibility, and the stack includes a service for them. It
saves the database and the app's keys together every day and keeps the newest
seven:

```sh
docker compose --profile backup up -d
docker compose --profile backup run --rm backup list
docker compose --profile backup run --rm backup once
```

Copy them off the machine, or set `BACKUP_PATH` to a directory on another disk or
a network share. Restoring, retention and the off-machine options are in
[backup.md](backup.md); `.github/scripts/backup-restore-check.sh` proves the
restore works and runs in CI.

## Upgrading

Releases are tagged, and `compose.yaml` pins the tag it shipped with, so nothing
upgrades by surprise. To move to a new release:

1. Read the [release notes](https://github.com/j01101111sh/cfb-poll-share/releases)
   for every version in between.
2. Take a backup (`docker compose --profile backup run --rm backup once`).
3. Set `IMAGE_TAG=<new version>` in `.env`.
4. Run:

   ```sh
   docker compose pull
   docker compose up -d
   ```

Migrations run by themselves on start. The full procedure, and what to do if a
migration fails, is in [UPGRADING.md](../UPGRADING.md). Setting
`IMAGE_TAG=latest` follows every release automatically, which is only sensible
if you accept upgrades without reading the notes first.

## When something is wrong

| Symptom | Look at |
| --- | --- |
| Every page redirects to `/setup/` | No admin yet. Step 4 of the quickstart. |
| "Bad Request (400)" or a CSRF error | `APP_BASE_URL` does not match the address in the browser. |
| Sign-in loops on `https` | The proxy is not setting `X-Forwarded-Proto`, or `APP_BASE_URL` says `http`. |
| No data after adding the key | `docker compose logs worker`, then `/ops/`. Check the key with *Test key* in the admin. |
| `/readyz` is not 200 | The JSON body names the failing check; see [health.md](health.md). |
| Logs | `docker compose logs -f web worker scheduler` |

## Where the commands are checked

Every `docker compose` service, profile and variable named in this guide is
checked against `compose.yaml` and `.env.example` by
`config/tests/test_self_hosting_guide.py`. The smoke test
(`.github/scripts/smoke-test-image.sh`) starts the same stack with
`docker compose up --detach` and waits for `/readyz`, and the `backup` CI job
runs the backup and restore commands. The browser steps (setup page, invites)
are covered by the end-to-end suite once it lands (#205).
