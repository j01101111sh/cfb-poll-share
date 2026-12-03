# Sign-in and passwords

Pages live under `/accounts/`: `login/`, `logout/` (POST only),
`password/change/`, `password/reset/` (email flow), `reset/<token>/`, `signup/` and
`invite/<token>/`.
Business logic is in `accounts/services/`; views only translate requests.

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
signup only in `open` mode. Until the invite model lands (E4-05, E4-07) no
token is valid, so an allowed invite URL answers 404.

## Logging

Sign-in, sign-out, failures and link events are logged by user id and client
address. Passwords, tokens, reset URLs and typed usernames are never logged.
