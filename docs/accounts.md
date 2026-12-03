# Sign-in and passwords

Pages live under `/accounts/`: `login/`, `logout/` (POST only),
`password/change/`, `password/reset/` (email flow) and `reset/<token>/`.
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

## Logging

Sign-in, sign-out, failures and link events are logged by user id and client
address. Passwords, tokens, reset URLs and typed usernames are never logged.

## Profile, deletion and deactivation

- `/accounts/profile/` lets a member edit their display name (shown on
  leaderboards; blank falls back to the username) and a display time zone.
  The zone only changes how templates render times, through
  `UserTimeZoneMiddleware`; every datetime stays aware UTC in the database.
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
