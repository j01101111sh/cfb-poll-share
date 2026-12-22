# Sign-in and passwords

Pages live under `/accounts/`: `login/`, `logout/` (POST only),
`password/change/`, `password/reset/` (email flow), `reset/<token>/`, `signup/` and
`invite/<token>/`.
Business logic is in `accounts/services/`; views only translate requests.

## First admin

<img src="images/setup-desktop.png" alt="First admin setup page, desktop" width="640"> <img src="images/setup-mobile.png" alt="First admin setup page, 360 px phone" width="180">

A fresh install has exactly one way to claim the first admin. The startup hook
`accounts.services.bootstrap.bootstrap_admin` runs on every container start:

1. If an active superuser exists, it deletes any leftover setup token and stops.
2. If `ADMIN_USERNAME` and `ADMIN_PASSWORD` are both set, it creates that
   superuser (the password must pass the password validators). A start never
   changes an existing account: if the username is taken by a non-admin the
   hook warns and uses step 3.
3. Otherwise it creates a `SetupToken` (`secrets.token_urlsafe(32)`) and
   writes it, with the `/setup/` URL, **straight to stderr**. It does not use
   `logging`, because the redaction filter would mask it. Find it in the web server's log
   output: `docker compose logs web` under Docker, or the terminal running
   the web server in a dev container or Codespace (there is no `docker` CLI
   there).

   The token is also saved to `DATA_DIR/setup_token` (`/data/setup_token` in
   the container, `/workspace/.data/setup_token` in the dev container) and the
   banner prints that path, so you can `cat` it instead of hunting the log.
   The file is created mode 0600 (private from the first byte, then renamed
   into place), is replaced on each start, and is deleted as soon as an admin
   exists. It is covered by `.gitignore` even if `DATA_DIR` is inside the
   checkout. It is best-effort: an unwritable `DATA_DIR` logs a warning and the
   console banner still works. Set `SETUP_TOKEN_FILE=false` to turn it off.

While no admin exists, every page except `/setup/` (and the health probes and
static files, which are answered earlier) redirects to `/setup/`. The page asks
for the token, a username and a password, compares the token in constant time
inside a transaction that locks the token row (so two visitors cannot both
win), creates the superuser, signs them in and deletes the token. Wrong tokens
count against the same per-IP limit as failed sign-ins. Once an admin exists,
`/setup/` answers 404.

The token is stored as written, not hashed, so that the web, worker and
scheduler containers all print the same value and a restart does not void the
one you copied. It is deleted, with its file, the moment an admin exists.
The file adds no new exposure: anyone who can read it can already read the
database row, and `secret_key` sits beside it with the same mode. Remove
`ADMIN_PASSWORD` from the environment after the first start.

## Rate limiting

Failed sign-ins are counted in the cache, which is Redis in production, in a
fixed window (`LOGIN_FAILURE_WINDOW_SECONDS`, 15 minutes by default):

- per username, `LOGIN_MAX_FAILURES_PER_USERNAME` (5), keyed on the typed name
  lowercased and trimmed, **whether or not the account exists**;
- per client IP, `LOGIN_MAX_FAILURES_PER_IP` (20).

A locked-out attempt is refused before the password is checked, so even the
right password fails until the window ends. A success clears the username's
counter but not the IP's. Counter keys hold a SHA-256 of the subject, never the
raw username. Every failure shows one message, and a wrong password, an unknown
username and an inactive account are indistinguishable.

Behind a reverse proxy the connecting address is the proxy's. Set
`TRUSTED_PROXY_HOPS` to the number of proxies that append to `X-Forwarded-For`;
the app then reads that many entries from the right, so a header forged by the
client is ignored. Leave it at 0 when nothing sits in front.

## Reset links

Every reset, staff-made or emailed, is a `PasswordResetLink` row:

- the token is `secrets.token_urlsafe(32)`; only its SHA-256 is stored;
- it works once and expires after `PASSWORD_RESET_TIMEOUT` (24 hours);
- a new link for the same user deletes that user's unused ones;
- opening the page does not spend it; setting the password does, inside one
  locked transaction, and a password change ends the user's other sessions;
- a wrong, used or expired token gets the same 404 page.

**Staff** open Users in the admin, tick one user and run "Create a password
reset link". The URL appears once in the page's messages; give it to the person
over a channel you trust. Only users with the change-user permission can do
this, and only superusers can reset superusers. The read-only "Password reset
links" admin page lists who got one and when.

**Email** is on only when `EMAIL_URL` is set (`smtp://` for STARTTLS,
`smtps://` for TLS). Then the sign-in page links to "Forgot your password?",
which emails a link to active accounts using that address and always answers
the same way. Requests are limited to 5 per client IP per window. With no
`EMAIL_URL`, those pages answer 404 and mail goes to the console log.

## Registration mode

`REGISTRATION_MODE` (a runtime setting: env, then admin, then default) decides
who can join. `accounts.services.registration` answers; views subclass
`RegistrationGatedView`, which checks the mode on every method, so a POST is
refused as well as a GET.

| Mode | `signup/` | `invite/<token>/` |
| --- | --- | --- |
| `invite_only` (default) | 403, "you need an invite" | allowed |
| `open` | public form, signs the new user in | allowed |
| `disabled` | 403, "signup is closed" | 403, "signup is closed" |

Changes made in the admin apply on the next request. The sign-in page links to
signup only in `open` mode. Open signup is rate limited (see
[Signup rate limit](#signup-rate-limit)) but has no email verification. For a
host reachable from the internet, prefer `invite_only`.

### Signup rate limit

In `open` mode each created account counts against the client IP in the same
cache-backed fixed window the sign-in limits use. The runtime settings
`SIGNUP_MAX_PER_IP` (5) and `SIGNUP_WINDOW_MINUTES` (60) set the limit; the
window starts at the first signup from an address and a lockout ends when it
does. Over the limit, a POST to `signup/` gets a 429 and the form with a
friendly message; the refusal is logged with the IP only, never form data.

- Only accounts actually created count, so typos and validation errors never
  lock anyone out. The check runs before the form is read.
- The IP is the one `TRUSTED_PROXY_HOPS` yields. Behind a reverse proxy, set it,
  or every visitor shares the proxy's address and one limit.
- Invite redemption is not throttled: tokens are 256-bit and single-purpose, so
  guessing is infeasible, and an invite is already a deliberate grant.
- Email verification stays out of scope; nothing in the app depends on email.

### Invite page

<img src="images/invite-signup-desktop.png" alt="Invite signup page, desktop" width="640"> <img src="images/invite-signup-mobile.png" alt="Invite signup page, 360 px phone" width="180">

`/accounts/invite/<token>/` shows username, display name, optional email and
password fields for a usable invite. The POST calls `redeem_invite` and signs
the new user in. Bad tokens and signed-in members never spend a use; an
unknown, expired, revoked or used-up token gets one 404 page. Rejected details
(taken username, weak password) show on the form and spend nothing. Responses
carry `Referrer-Policy: strict-origin` (no path, so the token stays out of
`Referer`; `no-referrer` makes browsers send `Origin: null` and CSRF rejects the
signup) and `Cache-Control: no-store`, and the log redaction filter masks `/invite/<token>/` paths.

## Logging

Sign-in, sign-out, failures and link events are logged by user id and client
address. Passwords, tokens, reset URLs and typed usernames are never logged.

## Profile, deletion and deactivation

- `/accounts/profile/` lets a member edit their display name (shown on
  leaderboards; blank falls back to the username) and a display time zone (a searchable box: type part of a city or zone name and pick a suggestion).
  An empty zone, the default, follows the `SITE_TIME_ZONE` runtime setting,
  which visitors see too. The zone only changes how templates render times,
  through `UserTimeZoneMiddleware`; every datetime stays aware UTC in the database.
- `/accounts/profile/delete/` deletes the account after a password check. The
  last active superuser cannot be deleted.
- **Owner rule for later models:** anything owned by a member (rankings,
  predictive models, picks) must use
  `ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)`
  and show its owner with `accounts.services.member_names.member_name`, which
  returns "Former member" for `None`. Deleting an account then never removes
  or rewrites graded history. Never use `CASCADE` for an owner.
- Staff deactivate or reactivate users from the user admin actions. A
  deactivated user cannot sign in and their sessions stop working, but the
  account and all their models stay. Staff cannot deactivate themselves, and
  only superusers can (de)activate superusers.

## Invites

An `Invite` is a bearer secret, stored like a password:

- the token is `secrets.token_urlsafe(32)`, shown once by `create_invite`, and
  only its SHA-256 is saved;
- `max_uses` is `1` (single-use), `N`, or blank for unlimited; `use_count`
  counts accounts created; `expires_at` and `revoked_at` end it;
- `redeem_invite` locks the invite row with `select_for_update`, validates the
  new user's details and password, creates the account (with `invited_by` set
  to the invite's creator) and writes an `InviteRedemption` row, all in one
  transaction. Rejected details do not spend a use;
- an unknown, expired, revoked or used-up token raises `InvalidInviteError`,
  which carries one message for all four;
- `find_usable_invite` is the read-only check for showing the sign-up page.

### Invite management page

<img src="images/invites-desktop.png" alt="Invite management page, desktop" width="640"> <img src="images/invites-mobile.png" alt="Invite management page, 360 px phone" width="180">

`/accounts/invites/` (nav drawer: "Invites") lets hosts create and revoke
invites without the admin. It needs the `accounts.manage_invites` permission;
superusers have it, and others get it from the admin (user or group
permissions). Staff status alone is not enough. Signed-out visitors go to
sign-in; signed-in users without the permission get a 403.

- The form offers an expiry preset (1 day, 7 days, never), a number of uses
  (1 to 1,000) and a note. "Never" is stored as a date 100 years out, because
  `expires_at` is required.
- The new link is built from `APP_BASE_URL` via `reverse("accounts:invite")` and
  shown once, in the response to the create POST, with a copy button
  (`frontend/src/copy.ts`). The response is `no-store`. Reloading or opening
  the list later cannot show the token again, since only its hash is saved.
- The list shows status (Active, Used up, Expired, Revoked), uses, expiry and
  note. Revoke is a POST that sets `revoked_at`; it never removes accounts
  already created from the invite.
- Permission checks live in `accounts/services/invite_management.py`, not only
  in the views.

`Invite.created_by` and `User.invited_by` are cleared if the creator is
deleted, so invitees keep their accounts and the history stays.
