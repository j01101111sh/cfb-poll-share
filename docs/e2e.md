# End-to-end tests

E13-04. The whole product, driven through a real browser against the built
image: the `e2e/` folder, run by the `e2e` CI job on every pull request.
`uv run pytest` ignores it (it needs a running stack and a browser).

## What it covers

One story, told twice: once in a 1280 px wide window and once at 360 px (a
phone, with touch). It starts from an empty database.

| Step | Test file | What happens |
| --- | --- | --- |
| 1 | `test_01_admin.py` | A fresh stack sends everyone to `/setup/`. A wrong token is refused, the real one (read from `DATA_DIR/setup_token`) claims the admin. |
| 2 | `test_02_invite_and_signup.py` | The admin creates an invite. A signed-out friend signs up from the link. |
| 3 | `test_03_browse.py` | Home, team and player leaderboards, search, matchup, leaderboard CSV download. |
| 4 | `test_04_ranking.py` | The friend builds a ranking from a template, another member opens its link, a stranger is sent to sign in, CSV export, Reddit export. |
| 5 | `test_05_model.py` | The friend makes the ranking a predictive model, the replay harness runs, the model page and each of its tabs, game log, upcoming picks and the predictive leaderboard render. |
| 6 | `test_06_brackets.py` | Staff enter a 12-team playoff field, a member cannot edit it, previews a bracket, and a stranger is sent to sign in. |
| 7 | `test_07_builders.py` | The formula builder (live preview, stat picker, a refused formula), the hand-ordered builder (add, reorder, save) and the Excel download. |
| 8 | `test_08_admin_and_accounts.py` | Ops pages for staff and 404 for everyone else, a revoked invite link, changing a password and back. |
| 9 | `test_09_graded_model.py` | With three graded picks: the scorecard (2 of 3), the headline tiles on the first screen and tappable tabs, the accuracy chart under the strict CSP, the game log and its CSV, and forking the locked model. |
| 10 | `test_10_browse_deeper.py` | Matchup with two teams, the player board with four sample players (rows, a position filter, the profile click-through) and its CSV download, conferences, the table drawer and the phone menu drawer, saving column defaults as a member, and live search. |
| 11 | `test_11_dark_and_taps.py` | Sampled pages (five public ones, plus the ranking builder signed in) pass the page checks with a dark colour scheme. On the phone pass, every control on five sampled pages is at least 44 by 44 px (inline text links, tick boxes whose label is the target, and clipped skip links are exempt). |
| 12 | `test_12_phone_pages.py` | The conferences page, BCS comparison, stage, game-points, formula, consensus and hand-ordered builders and the brackets list open cleanly, and on the phone pass every control is at least 44 by 44 px. |
| 13 | `test_13_ranking_types.py` | The game-points builder (rule, preview, save, reopen, refused with no rule), the multi-step builder (formula stage into a combining stage, refused when the last stage does not combine), the consensus builder (poll plus the member's ranking, recompute, refused with one source), adjusting a ranking by hand (move, pin, save, and the failure page for a ranking with no teams) and the BCS-style comparison page. The sample has no computer ratings, so rating sources and rating columns are not exercised. |
| 14 | `test_14_forum.py` | The forum index and General open, a member starts a thread, replies and edits the opening post, search finds the thread, a signed-out visitor is sent to sign in, a second member reports a post and staff hide, restore, lock and unlock from the queue and the thread and read the edit history, and a member gets 403 on the report queue. |
| 15 | `test_15_accounts_and_notifications.py` | Staff make a password reset link in the admin and the member uses it once (a second visit is a 404, the old password stops working), the self-service reset page is a 404 without `EMAIL_URL`, editing the profile, signing out, deleting an account (and refusing a wrong password), a forum reply reaching the author's inbox (bell count, Open marks it read, Delete), and saving notification preferences. |
| 16 | `test_16_favorites_views_and_game_page.py` | The week 1 slate opens a game page (score, status, link to a team), discussing a game in the forum lists the thread on the game page, pinning and unpinning a team and a model (the pin shows on the home page), and saving a leaderboard view, finding it in the list, reapplying, renaming and deleting it. |
| 17 | `test_17_model_extras.py` | The projection page and recompute button, the weekly slate and its "this week" redirect, the ranking and model share panels (a real SVG, download header, PNG download), share images refused to a signed-out visitor, the web backtest (start, wait for the report, owner only), and model comments (another member posts, the owner replies, hides, shows and deletes; a report count; comments off and on; no posting when signed out). |
| 18 | `test_18_compare_fork_group_poll.py` | Comparing two rankings (agreement, biggest gaps, the rank-by-week chart) and a link name nobody has, a second member forking the friend's ranking, retitling the copy and finding the original untouched and not editable, and the Group Poll: casting a ballot, building the poll with the same step the hourly job runs, the table, voters, the Reddit and Discord posts, and withdrawing the ballot. |
| 19 | `test_19_member_brackets.py` | With a 2025 field that stays open (`seed_field_script.py`): the what-if from a ranking, a model's preview explaining that the sample cannot score twelve seeds (and offering no lock), a member picking all 11 games round by round, saving and reopening, sharing the entry so it shows in the pool while its picks stay hidden from others, changing an early pick clearing the later ones, signed-out visitors sent to sign in, and a member refused the field editor. |
| 20 | `test_20_builder_options.py` | With synthetic box scores added to the sample (`seed_box_scores_script.py`): last N games and recency weighting previewed, saved and reopened, the FBS-only and reach-back options saved, an out-of-range recency refused, the team page's FBS and conference medians and its opponent filter (status line, linkable address), and a simulation of a model frozen at week 3. |
| 21 | `test_21_staff_features.py` | Webhooks (add a generic endpoint, rename it, send a test that fails against a closed port without showing the URL, delete it, a loopback URL refused unless allowed, 404 for members, a login redirect for strangers), the manual sync and backfill estimates and confirming a sync, the ops panels including pick locking, and turning the Group Poll off in Site settings (404 and no link, then restored). |
| 22 | `test_22_small_routes_and_seeds.py` | Health, manifest, favicon, team logo and legacy ranking routes; computer ratings (BCS, consensus, SP+ formula, strength of record); player game log, splits and trend |
| 23 | `test_23_game_efficiency.py` | A formula of `off_success_rate` ranks teams from season stats; with a last-3-games filter it is refused with an explanation while no per-game efficiency counts exist. After the counts are written (`e2e/support/seed_efficiency_script.py`, what the `game_advanced` sync stores, docs/game-efficiency.md) the same filter previews the sample teams. It runs late because the counts change which stats are available under a filter, and on the first viewport pass only. |
| 24 | `test_24_builder_in_place.py` | The stat ranking builder adds and removes a stat in place (no reload, the title and scroll position kept, focus on the "Add a stat" tab or the section heading, a status message for screen readers), then saves. The stat builder's steps each pass the page checks, and Save with an empty title returns to Basics. With JavaScript turned off the same buttons post the whole page and Save still works. The game-points builder (rules) and the multi-step builder (stages and terms) do the same, and all three builders work with JavaScript off. |

The second pass skips what only happens once (the admin is already claimed, so
it checks that `/setup/` is gone and signs in).

## What every test checks

- **Console and CSP.** Any console error, uncaught page error or
  Content-Security-Policy violation fails the test (`e2e/conftest.py`,
  `ConsoleGuard`). A failed subresource also logs a console error, so a 404 on
  a script or image fails too. A test that expects one marks itself
  `@pytest.mark.allow_console("text")`.
- **Failed requests.** Any request that fails (a dropped connection, a blocked
  asset) or any response with a status of 500 or more fails the test, even when
  nothing reaches the console, so a broken htmx swap is caught. Requests the
  browser aborts itself (`net::ERR_ABORTED`, such as a replaced navigation or a
  download) are ignored. `allow_console` also covers these messages.
- **Accessibility.** Every page opened with `visit()` runs
  [axe-core](https://github.com/dequelabs/axe-core) (through
  `axe-playwright-python`). Any *serious* or *critical* violation fails.
  Findings that are filed but not fixed are listed in `KNOWN_VIOLATIONS` in
  `e2e/support/checks.py`, each with its issue number. Remove an entry when its
  issue is fixed.
- **Layout.** The page must have an `h1`, and must not scroll sideways (a page
  wider than the window).

## Data

The stack has no CollegeFootballData key and makes no CFBD calls. The suite
seeds the committed, synthetic 2025 sample (`seed_dev_data --no-community`, see
[dev-seed.md](dev-seed.md): the demo community content is left out so every test starts from its own accounts) by running the command in the web container with
`DJANGO_SETTINGS_MODULE=config.settings.dev`, because the seed and replay
commands refuse to run under the production settings. The sample has no players, so the suite adds four synthetic ones
(`e2e/support/seed_players_script.py`: two quarterbacks and two running backs
with season totals, no game logs). The sample is tiny (three
ranked teams), so the model makes no picks during the replay. `test_09` therefore
writes three picks itself (`e2e/support/seed_graded_picks_script.py`, run in the
stack with `manage.py shell -c`): it locks the member's model, adds a pick one day
before each of three games and grades them with the real grading service, two
right and one wrong. That gives the scorecard, the accuracy chart, the graded game
log, its CSV export and the fork something to show.

## Running it in CI

CI runs each viewport pass as three parallel jobs, `e2e pass (desktop-1280, shard 1/3)` through `e2e pass (phone-360, shard 3/3)`, each with its own stack. `E2E_VIEWPORTS` picks one name from `e2e/support/config.py` (a comma-separated list works too; unset runs both, as locally). `E2E_SHARD=<i>/<n>` runs the i-th of n contiguous slices of the sorted `e2e/test_*.py` modules (unset runs all). Modules build their own state through fixtures, so a slice runs alone; slices are contiguous so a module meant to run last stays in the last shard, and new modules are picked up automatically. A small `e2e` job gathers all six so the check name stays stable. The replay harness runs on the desktop job only.

`.github/scripts/e2e-test-image.sh <image>` starts `compose.yaml` with
`.github/e2e/compose.override.yaml` (the image under test, no
`ADMIN_USERNAME`), waits for `/readyz` and runs pytest from the host. The replay
harness needs `time-machine`, a development dependency the image does not ship,
so the script installs the locked version into `/tmp/dev-deps` in the running
container (`E2E_EXTRA_PYTHONPATH`). Failure screenshots and every service's log go to `e2e-logs/`, which the job uploads.

## Running it on your machine

Against the Compose stack (build the image first, `docker build -t cfb-poll-share:e2e .`):

```sh
uv sync
uv run playwright install chromium
.github/scripts/e2e-test-image.sh cfb-poll-share:e2e
```

Against a stack you already run (for example `cfbweb`, `cfbworker` and
`cfbscheduler` in a dev container), start it with no admin and run:

```sh
E2E_BASE_URL=http://localhost:8000 \
E2E_EXEC="uv run" E2E_DATA_DIR=/path/to/DATA_DIR \
uv run pytest -c e2e/pytest.ini e2e
```

Run the whole folder for the real check. A single module also works against
a fresh stack: fixtures create what an earlier module would have left behind
(`admin_ready`, the `friend` account of `member_page`, `ranked`, `modelled`),
through the stack's own `manage.py shell` or the same UI steps the journey uses
(`e2e/support/journey.py`). Tests inside one module still build on each other
(the bracket field, the graded model). Tests marked `one_viewport` (permission
checks, downloads, command-line checks) run on the first viewport pass only.
The run leaves its admin, friends and rankings in that stack, so use a throwaway one.

| Variable | Default | Meaning |
| --- | --- | --- |
| `E2E_BASE_URL` | `http://localhost:8000` | Must equal the stack's `APP_BASE_URL`. |
| `E2E_SHARD` | unset | `i/n`: run only slice i of n of the test modules (CI uses `1/3` to `3/3`). Read by `.github/scripts/e2e-test-image.sh`. |
| `E2E_EXEC` | empty | Words placed before each command run "inside" the stack, such as `docker compose exec -T web`. |
| `E2E_DATA_DIR` | `/data` | Where the stack keeps `setup_token`. |
| `E2E_ADMIN_USERNAME`, `E2E_ADMIN_PASSWORD` | `e2e-admin` and a fixed test passphrase | The admin the first test creates. |
| `E2E_CHROMIUM_PATH` | unset | Use this Chromium instead of Playwright's download. |

## Found by this suite

Writing it found three real bugs, fixed in the same change or filed:

- The invite sign-up form could not be submitted in a browser: the page sent
  `Referrer-Policy: no-referrer`, so browsers sent `Origin: null` and CSRF
  answered 403. It now sends `strict-origin`.
- A ranking's poll comparison table made the whole page scroll sideways on a
  phone: screen-reader text inside the table was positioned against the page,
  outside the table's scroll box. The scroll box is now `relative`.
- Search results nested a link inside a listbox option (#433, fixed in PR 444).
