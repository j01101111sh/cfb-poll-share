# Screenshots

Images used by the README and the docs. Each page has a `-desktop` (1280 px wide) and a `-mobile` (360 px wide) version, saved as palette PNGs to keep the repository small.

All data is invented demo data, not CFBD data: 32 FBS teams across four conferences with made-up stats, AP, Coaches and CFP polls, a few players, four public rankings and a few invites. Team names are real, so the numbers must not be read as real results.

| Page | Files |
| --- | --- |
| Team leaderboard (`/leaderboards/`) | `leaderboards-*` |
| Player leaderboard (`/leaderboards/players/`) | `player-leaderboards-*` |
| Model page, Overview tab (`/models/<slug>/`) | `model-page-*` |
| Ranking builder (`/rankings/new/?template=balanced_efficiency`, Stats step) | `ranking-builder-*` |
| Ranking results (`/r/<slug>/`) | `ranking-results-*` |
| Rankings gallery (`/rankings/`) | `ranking-gallery-*` |
| Operations dashboard (`/ops/`) | `ops-dashboard-*` |
| First admin setup (`/setup/`, on an empty database) | `setup-*` |
| Invite signup (`/accounts/invite/<token>/`) | `invite-signup-*` |
| Invite management (`/accounts/invites/`) | `invites-*` |

There is no home page yet, so none is shown. Long pages are cut off after the first screens.

To retake them, run the app against a scratch Postgres and Redis, fill it with the test factories (`stats/tests/factories`, `rankings/tests/factories`), sign in as a staff user, and capture each URL with Playwright at both widths. Pass `fullPage: true` and crop to the height you want.
