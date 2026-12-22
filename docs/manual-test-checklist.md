# Manual test checklist

Work through this in a Codespace ([`codespaces.md`](codespaces.md)). Items
marked 🔍 were not run in a real browser when they merged. Predictions
(E8 to E10) and the profile pages (E11) are in sections 11 to 14. Later
features (forum, comments, favorites, comparisons, simulations, slate, images,
opponent-adjusted stats, notifications, group poll, webhooks, saved views,
bracket pool, small leaderboard and team page changes) are in sections 15 to 31.
Feature toggles and per-game efficiency stats are in sections 32 and 33.
Sections 35 to 41 cover the later builder, comparison, explorer and logging
changes. Sections 1 to 4 and 33 need a real CFBD key or real syncs.
Not covered: the saved column default (#304) and profile links from rows (#303).

**Seeded start.** A new codespace seeds itself on create (`seed_dev_data
--if-empty`, zero CFBD calls), so most sections below can use the demo content
instead of building their own. See [`dev-seed.md`](dev-seed.md), section 6.
Sections that can start from it say **Seeded:** at the top. The accounts sign in
with the password `demo-pass-2025`: `demo-staff` (staff, not a superuser),
`demo-ava`, `demo-ben`, `demo-cleo` and `demo-dan` (members). The sample's team
names, games and numbers are synthetic, and its games are all in the past.
Anything that needs real teams, real kickoffs or CFBD stays manual and is marked
**Manual only**.

## 0. Codespace setup

- [ ] Create a 4-core codespace, optionally with the `CFBD_API_KEY` secret.
- [ ] Run `cfbup`, then open port 8000. No 400
      or CSRF error (otherwise check `echo $APP_BASE_URL`).
- [ ] `/healthz` and `/readyz` answer 200.
- [ ] The seed ran: `/leaderboards/` has data and you can sign in as
      `demo-ava` / `demo-pass-2025`. If not, run `cfbseed --force`. For a clean
      start run `cfbresetdb && cfbseed`. `cfbseed --no-community` gives the
      warehouse alone (use it for sections 1 and 2 if you want an empty site) and
      `--no-demo-games` leaves the synthetic schedule out. Seeding twice adds
      nothing.

## 1. First-admin setup (E4-03)

**Manual only.** The seed makes no superuser, so `/` still redirects to
`/setup/` on a seeded database (`demo-staff` is staff only). To see it with no
other users, run `cfbresetdb` and `cfbseed --no-community` first.

- [ ] `/` redirects to `/setup/`.
- [ ] A wrong token is refused. The printed token plus a username and password
      signs you in and lands on the ops dashboard (`/ops/`), and `/setup/`
      then answers 404.
- [ ] Restarting `cfbweb` prints no new token.

## 2. Accounts, invites and rate limit (E4, #314)

**Seeded:** sign-in, sign-out, password change, the delete-account step and
the "Former member" check can use `demo-dan` (delete it after, then rerun
`seed_dev_community` to get it back). Invites and password resets need the
superuser you made in section 1.

- [ ] Sign in (a wrong password is rejected), sign out (POST only), change
      password at `/accounts/password/change/`.
- [ ] `/accounts/invites/` as superuser: create an invite (expiry, uses, note).
      The link is shown once, built from `APP_BASE_URL`, and Copy works. 🔍
      A refresh asks to resubmit and would create a second invite.
- [ ] Sign up from the link in a private window. Reuse past its limit is
      refused.
- [ ] `/accounts/invites/` as a non-superuser gives 403 (anonymous goes to
      sign-in).
- [ ] With `REGISTRATION_MODE=open SIGNUP_MAX_PER_IP=2`, two signups from one
      browser work and the third shows "Too many accounts" (HTTP 429).
      Validation errors never count.
- [ ] Staff issues a password reset link in the admin. It works once. Only a
      superuser can reset a superuser.
- [ ] `/accounts/profile/`: delete a throwaway account. Its rankings stay and
      show "Former member".

## 3. Sync, backfill and quota (E5, E12)

- [ ] Set the key at `/admin/core/sitesetting/cfbd-key/` (stored encrypted).
      Test key costs one call.
- [ ] `cfbd_backfill --seasons 2026 --dry-run` prices the run, spends nothing,
      and refuses a plan that would pass the reserve.
- [ ] `/ops/sync/` backfill wizard: confirm, watch progress, cancel mid-run,
      start again. It resumes without repeating finished resources. 🔍
- [ ] Manual single-week sync works. `cfbd_backfill --status` matches.
- [ ] `raw_archive_size` shows stored responses.
- [ ] With `SYNC_ENABLED=true`, `first_sync` runs within about 5 minutes.
- [ ] Data quality findings and a quota snapshot appear after a run.

## 4. Ops dashboard (E12)

- [ ] `/ops/` as staff: Quota, Sync runs, Worker and Data quality panels
      refresh by themselves (60, 30, 30 and 60 s). Pick locking is a
      placeholder.
- [ ] Stop the worker. The heartbeat goes stale and flags.
- [ ] Non-staff signed-in users get 404 on `/ops/`; anonymous visitors are sent to the login page and return to `/ops/` after signing in.

## 5. Base layout and CSP (E1, E3)

- [ ] `/ui-kit/` at 360, 768 and 1280 px, light and dark. The drawer opens,
      targets are at least 44 px, tables scroll sideways.
- [ ] No CSP violations or console errors on any page below.

## 6. Leaderboards, search and columns (E6)

**Seeded:** the sample has few teams, so pagination and the minimum-sample
check are thin. Use a full snapshot (`cfbseed --release ...`) for those.

- [ ] `/leaderboards/`: switch tabs (offense, defense, special teams,
      efficiency, scoring). Season, conference and division persist.
- [ ] "Rank by" a derived stat (yards per game) sorts correctly.
- [ ] Minimum sample and "Show teams below the minimum" (dash for rank).
- [ ] Sort, paginate and Back: the URL updates and the table swaps without a
      full reload. 🔍 Repeat with JS off.
- [ ] Row drawer opens. Column picker saves and persists across reload.
- [ ] `/leaderboards/players/`: the position filter changes the starting tab
      (QB passing, RB rushing). A named category wins.
- [ ] Header search (2 or more letters): arrow-key combobox, near-miss
      spellings, JS-off form.
- [ ] Repeat one view at 360 px.

## 7. Ranking builder (E7-04, E7-05) 🔍

**Seeded:** `demo-ava` owns weighted rankings to edit, and the starters are in
`?template=`.
Adding and removing a stat, and moving a weight, no longer reload the page: see
section 35.

- [ ] `/rankings/new/` and `?template=` for each starter.
- [ ] Add and remove stats, weight slider (0.0001 to 100). Without JavaScript
      these are full-page submits.
- [ ] Preview updates without saving (htmx POST to `/rankings/preview/`).
- [ ] Enter in a field saves. Check the 360 px layout.
- [ ] Edit your own ranking (owner only, staff gets 403). It changes in place.

## 8. Results, poll deltas and as-of weeks (E7-06, #316) 🔍

**Seeded:** open any demo ranking (for example `Ground game and defense`). The
sample has few polls, so NR and dash cases are easier to hit than with a snapshot.

- [ ] Ranking detail: pick poll (AP, Coaches, CFP) and week.
- [ ] ▲ means the ranking rates the team higher than the poll. NR means the
      poll was released but the team is unranked. A dash means no poll that
      week.
- [ ] Row drawer shows contribution bars.
- [ ] Latest week uses season-to-date stats. An earlier week uses only games
      before that week's first kickoff. Week 1 ranks nothing.
- [ ] A stat with no box-score source (allowed yards) is listed unavailable and
      weights are rescaled.

## 9. Gallery, forking and visibility (E7-07, E7-09)

**Seeded:** the gallery has public and link-only rankings of every type, a
fork (`Dan's top ten`) and consensus and adjusted copies. `demo-ben`'s `Offense
first` is link-only. Staff hiding a ranking needs `demo-staff`.

- [ ] `/rankings/`: anonymous redirects to login. Members see public rankings.
- [ ] A link-only ranking opens by link but is not in the gallery or search.
- [ ] Fork someone else's ranking: it starts link-only, credits the original,
      and the original's fork count rises.
- [ ] Staff hides a ranking: everyone but owner and staff gets 403.

## 10. Permalinks (E7-08) 🔍

**Seeded:** use any demo ranking's `/r/<slug>/`.

- [ ] `/r/<slug>/` is canonical and survives a rename.
- [ ] `/rankings/<slug>/?week=…` redirects permanently and keeps the query.
- [ ] `?poll=ap&week=10` reproduces the view. Bad values fall back to defaults.
- [ ] Copy link copies a URL built from `APP_BASE_URL`, updates when the
      selectors change, and works in another signed-in browser.

## 11. Predictive models (E8) 🔍

**Seeded:** sign in as `demo-ava`. `Ground Game Rater` has v1 locked before the
season and v2 forked, `Win Ledger` is a second model, `demo-ben`'s `Pace Draft`
is an unlocked draft, and `demo-cleo`'s `Late Bloomer` missed its first locks.
The picks, grades, audit log and two lock sweeps are already there. The seeded
games are in the past, so the countdown and the lock-in-real-time steps are
**Manual only**: they need a ranking you own, a synced season with upcoming games,
and the worker and scheduler running (or `lock_sweep` run by hand).

- [ ] On your own ranking, **Make predictive model** opens
      `/rankings/<slug>/make-predictive/`. The preview says **Not locked**.
      Another member's ranking offers no such button (fork it first).
- [ ] HFA outside -10 to 15 is refused. Submit creates `<name>-v1`, link-only.
- [ ] Before the lock window, `/models/<slug>/picks/` shows provisional rows
      with a countdown. After the sweep inside the window, they show a lock
      icon and the time made.
- [ ] The locked model's page shows no edit control for the recipe. **Fork as
      v2** (owner only) opens the form on the Versions tab, and sending it makes
      an unlocked copy. Staff and others get 403.
- [ ] The Overview, Picks, Recipe, Versions and Activity tabs work with JS off
      and keep the season filter. At 360 px every tab is reachable.
- [ ] Cancel or move a game in the admin and run the sweep. The pick is voided
      and a moved game locks again for the new date.
- [ ] The ops dashboard lock panel lists the sweep and any missed locks.

## 12. Grading and the scorecard (E9, E10) 🔍

**Seeded:** open `Ground Game Rater` as any member. It has graded picks, so the
tiles, accuracy chart, game log and baselines are all there. Grading after a real
sync is **Manual only**.

- [ ] After a game finishes and a sync runs, the model page shows SU, close-game
      and Vegas-disagreement tiles beside Vegas, AP and CFP on matched games.
- [ ] The accuracy chart and the table under it agree. Check it at 360 px.
- [ ] `/models/<slug>/games/` filters by week, result, close games and Vegas
      disagreements. Not-graded games list a reason.
- [ ] CSV and JSON links on the game log carry the filters.
- [ ] Changing the season filter changes every tile.

## 13. Predictive leaderboard (E10-04)

**Seeded:** the leaderboard lists the locked models. `Pace Draft` is a draft and
`Late Bloomer` has few graded games, so check Provisional with them. Link-only
models are absent.

- [ ] `/predictions/` needs sign-in. Order by **SU accuracy** and by **SU
      versus Vegas**. Each row shows its matched n.
- [ ] An owner below the minimum graded games appears under **Provisional**.
- [ ] A link-only model is absent. Expanding a row lists other versions.

## 14. Profiles, matchup and exports (E11)

**Seeded:** the sample's team names are synthetic and it has no player stats
(and `FEATURE_PLAYER_STATS` is off by default). Use a real snapshot for the
profile and player checks.

- [ ] `/teams/<id>/` and `/players/<id>/`: bars, trend (stat switch works
      without JavaScript), game log, roster links. Player names on leaderboards
      open the profile.
- [ ] `/matchup/`: pick two teams and a site. The address holds every option.
      A model adds a projection.
- [ ] Exports from leaderboards, a ranking, a game log and a team log download.
      A ranking also offers Excel and a Reddit post.
- [ ] `/` shows the home page.

## 15. Forum (#479, #541, #542)

**Seeded:** sign in as `demo-ava` and, in a private window, `demo-staff`.
The forum has the starter categories plus a staff-only one, threads with
replies, an edited post with history, a locked thread, threads linked to a team,
a game and a ranking, and a reported post in the staff queue. The posting rate
limits and the new-account wait still need a fresh account.

- [ ] `/forum/` as anonymous goes to sign-in. As a member it lists the four
      starter categories.
- [ ] Start a thread and reply. Markdown renders (bold, list, link); raw HTML
      and `<script>` show as text.
- [ ] A brand-new account is refused with a wait message until
      `FORUM_MIN_ACCOUNT_AGE_MINUTES` has passed. Staff are not refused.
- [ ] **Edit** your own post: it shows "edited". After the edit window (or with
      `FORUM_EDIT_WINDOW_MINUTES=1`) the button is gone. You cannot edit someone
      else's post.
- [ ] Staff open **history** on an edited post and see the earlier versions.
      Members get 403 or 404 there.
- [ ] Report a post (once only, not your own). Staff see it at `/forum/reports/`
      and can hide it or dismiss the report.
- [ ] Staff lock, hide and restore a thread. Members get 404 on a hidden
      thread, and cannot reply to a locked one.
- [ ] Search at `/forum/search/?q=`: a word in a title and a word in a reply both
      match. One letter is refused. A hidden thread only matches for staff.
- [ ] "Discuss in the forum" on a ranking, a team profile and a game page
      prefills the new thread's link.
- [ ] Check the forum home, a thread and the edit form at 360 px.

## 16. Model comments (#480)

**Seeded:** `Ground Game Rater` and `Win Ledger` have comments from several
members, a reply and a reported comment. Sign in as `demo-ava` (owner) and
`demo-ben`.

- [ ] On the Activity tab of another member's model page, post a comment and a reply. A reply to a
      reply is not offered. HTML shows as text.
- [ ] As the owner, turn comments off and on. Existing comments stay, and the
      form disappears while off. This works on a locked model.
- [ ] Owner hides a comment (marked Hidden to them, gone for others), shows it
      again, then deletes one with a reply.
- [ ] A second member reports a comment once. The owner sees the count.
- [ ] The eleventh comment inside 10 minutes is refused.
- [ ] Anonymous visitors see no comments.

## 17. Favorites and the personal home page (#497)

**Seeded:** the demo members have pinned teams, a conference and a model. Sign in
as one of them to see Pins, Your models and New from the group. The seeded games
are past, so Upcoming games stays empty.

- [ ] **Pin team**, **Pin \<conference\>** (team page) and **Pin model**
      (model page). Pinning twice does nothing wrong. Repeat with JS off.
- [ ] `/` while signed in shows Pins, Upcoming games, Your models and New from
      the group. A pinned model's *locked* pick shows under an upcoming game;
      an unlocked one shows none.
- [ ] A 26th pin of one kind is refused.
- [ ] Another member and anonymous visitors never see your pins.
- [ ] Unpin everything: the plain home page returns. Check at 360 px.

## 18. Compare two rankings (#493)

**Seeded:** compare `Ground game and defense` with `Offense first`, or with its
fork `Dan's top ten`.

- [ ] On a ranking page, follow the compare link. `/rankings/compare/` opens
      with `a` filled in.
- [ ] Choose a second ranking (and the same ranking at a different week).
      Spearman, Kendall and the overlap size show. Biggest gaps lists ten teams.
- [ ] **Show trajectory** builds the chart and table (slow on a long season).
      Pick another team.
- [ ] Rankings from two different seasons say the seasons differ. A ranking you
      cannot open gives 403.
- [ ] Check at 360 px.

## 19. Rest-of-season projection (#502, Monte Carlo)

**Manual only:** the seeded schedule has no games left to play, so a projection
has nothing to project. Use a real season in progress.

- [ ] On a model page's Picks tab, **See the rest-of-season projection** opens
      `/models/<slug>/projection/`. Before a run, it says nothing is computed.
- [ ] As the owner, **Recompute projection**. With the worker running it
      finishes. Expected wins, bowl, undefeated and conference odds appear,
      with the "provisional, not a pick" note and the as-of time.
- [ ] Another member can read it but has no Recompute button.
- [ ] No pick, grade or lock appears on the model afterwards.

## 20. Simulate as of a past week and backtests (#521, #500)

**Seeded:** `Ground Game Rater` already has one saved season simulation. Start a
new one as `demo-ava`. A backtest needs a season with finished games, which the
seed provides for one season only.

- [ ] Model owner: **Simulate as of a past week**. Week 1 is refused. A valid
      week runs in the background and the page refreshes itself.
- [ ] The result carries "Simulation, not a tracked pick", the chart and the
      per-game table. The scorecard and leaderboard do not change.
- [ ] A non-owner (and staff) gets 403 on a simulation. `simulate_model` works
      from the command line.
- [ ] On your ranking, **Backtest on a past season** runs and shows the
      "Historical backtest, not on the leaderboard" badge. It is absent on a
      hand-ordered ranking. A season with no finished games is refused.
- [ ] Eleven starts in an hour are refused.

## 21. Scorecard extras (#490)

**Seeded:** `Ground Game Rater` has graded picks.

- [ ] On a model with graded picks, the scorecard shows an against-the-spread
      record, the calibration chart (with its table) and best and worst calls.
- [ ] Check the chart and table at 360 px.

## 22. Game page and team profile additions (#557, #550, #552, #556)

**Seeded:** any game works. The forum has threads linked to a game and a team.
Median and Power 4 checks need a snapshot with real conferences.

- [ ] `/games/<id>/` shows the header, both sides with links, the status, and
      the forum threads you may open. Anonymous sees the game and a sign-in
      note for threads. A cancelled game says Cancelled.
- [ ] A forum thread attached to a game links to its game page.
- [ ] Team page: under each percentile bar the FBS median and conference
      median show. An FCS team has a dash for FBS median, an independent a dash
      for conference median.
- [ ] Add `?opponents=p4` and `?opponents=conference`: record, game log, splits
      and trend change. Percentile bars do not. The choice survives a season or
      trend-stat change. An independent team on `conference` shows the empty
      state with a link back.
- [ ] `/teams/NEB/` opens the profile. `/teams/neb/` redirects (301) to
      `/teams/NEB/`, and `/teams/<id>/` redirects to the code URL. The game log
      export works under the code URL too.

## 23. Ranking game filters and recency weighting (#494, #495)

- [ ] In the builder, turn on FBS opponents only, then last N games (with and
      without reach back). The page says "Ranked season to date from game box
      scores" and names the filters.
- [ ] Last N plus a prior-year mode is refused.
- [ ] Turn on in-season recency weighting: the ranking changes and an earlier
      week still uses only earlier games.
- [ ] Game-points, hand-ordered and consensus rankings do not offer these.

## 24. Weekly slate (#491)

**Seeded:** the models' locked picks are in the slate for the seeded weeks.
`/predictions/week/` redirects only when a game is still to play, so open
`/predictions/week/<n>/` directly.

- [ ] `/predictions/week/` redirects to the next week with a game to play.
- [ ] `/predictions/week/<n>/` lists each game with the Vegas favorite,
      home/away vote count, model consensus and each model's locked pick.
      Provisional, voided and link-only models (other people's) never appear.
- [ ] `season`, `part` and `view=disagreements` filter the list and keep the
      recap totals for the whole week. Each game links to its game page.
- [ ] After final scores sync, picks show right or wrong and the recap lists
      the games that split the models. Check at 360 px.

## 25. Share images and opponent-adjusted stats (#496, #501)

**Seeded:** a ranking, a scorecard and the demo bracket all have images.

- [ ] On a ranking, a scorecard and a bracket, **Share as an image** shows a
      preview. **Download SVG** works with JS off; **Download PNG** is hidden
      then and saves a 2x image with JS on.
- [ ] `top=10` and `top=25` change the ranking card. A link-only ranking's card
      carries no permalink.
- [ ] Anonymous visitors are sent to sign-in. A hidden ranking's image gives 403
      to everyone but its owner and staff.
- [ ] Leaderboards show the eight `adj_` team stats and can rank by them.
- [ ] A ranking using one of them works in the builder and for an earlier week,
      and is unavailable when a game filter is on.

## 26. Notifications (#568)

**Seeded:** the demo accounts are enough for the triggers; the seed itself writes
no notifications.

- [ ] The header bell links to `/accounts/notifications/` and shows the unread
      count. Anonymous visitors see no bell.
- [ ] Reply to someone else's forum thread: the thread author gets a
      notification. Replying to your own thread tells nobody.
- [ ] Comment on someone else's model: the owner is told. Report a comment: the
      owner is told.
- [ ] After a grading run (or a lock sweep that misses a game) the model owner
      gets one message per model.
- [ ] Report a forum post: staff are told, the reporter is not.
- [ ] **Open** marks one read and goes to its page. **Mark all read** and
      **Delete** work. Another member's notification answers 404, even for
      staff.
- [ ] In settings, switch a kind off and repeat its trigger: nothing arrives.
      Staff-only kinds show for staff only.
- [ ] Check the inbox and settings at 360 px.

## 27. Webhooks (#577)

Staff only. Use a throwaway Discord, Slack or ntfy URL. **Seeded:** `demo-staff`
owns a disabled demo endpoint when `FIELD_ENCRYPTION_KEY` is set. Real deliveries
are **Manual only**.

- [ ] `/ops/webhooks/` is linked from `/ops/`. Non-staff and anonymous visitors
      get 404.
- [ ] Add an endpoint and use **Send test**. The message arrives and the page
      shows the host only, never the URL or secret.
- [ ] A Generic JSON endpoint with a secret carries a valid
      `X-Signature-256` header.
- [ ] An `http://` URL and a private or loopback address are refused unless
      **Allow a private or loopback address** is ticked. A URL with a password
      is refused.
- [ ] A failing endpoint (a 500) retries after 1, 5 and 30 minutes and then
      stops. A 404 is not retried. Deliveries show on its edit page.
- [ ] An endpoint with no events ticked gets every event.

## 28. Group Poll (#567)

**Seeded:** a Group Poll release built from three members' ballots exists, so the
table, voters and post pages can be read straight away. Casting and withdrawing a
ballot needs a member such as `demo-dan`.

- [ ] **Group Poll** on the rankings gallery opens `/group-poll/`.
- [ ] `/group-poll/ballot/`: choose one of your own rankings as your ballot.
      Another member's ranking is not offered. Choose **No ballot** to withdraw.
- [ ] With two ballots and a stored poll week, the hourly job (or wait for it)
      builds the newest week once. First place is 25 points, and ties break by
      first-place votes. Movement shows `+n`, `-n`, `=` or `NEW`.
- [ ] Teams past 25th appear under "Also receiving votes". The row drawer shows
      first-place votes, ballots and the high-low spread.
- [ ] Edit or delete a ranking, or switch your ballot: the past poll does not
      change.
- [ ] `/group-poll/post/` shows the Reddit Markdown table and the Discord
      block. Copy and the `.md` download work. A team name with Markdown
      characters cannot break the table.
- [ ] Check the poll at 360 px.

## 29. Saved leaderboard views (#575)

**Seeded:** the demo members have saved views.

- [ ] On a team or player leaderboard, open **Columns**, set filters and
      columns, and use **Save this view**.
- [ ] The account menu lists it. Opening it restores the tab, filters and
      columns.
- [ ] `/leaderboards/views/` renames and deletes. A duplicate name
      (any case) and a 51st view are refused.
- [ ] Another member cannot see or open your view (404). Anonymous visitors
      are sent to sign-in.

## 30. Human brackets and the pool (#503)

**Seeded:** `demo-staff` owns a 12-team field with one model bracket and two
member entries, so the pool, scoring and sharing can be read now. Entering
picks needs picks to be open (before the first kickoff), which the seeded past
season is not: that part is **Manual only**.

- [ ] `/brackets/field/<season>/<format>/enter/`: a game opens once its feeder
      games have picks. Save one round, then the next opens.
- [ ] Change an early pick: later picks that depended on it clear.
- [ ] Another member cannot see your picks before the first kickoff. After the
      lock, picks cannot change, but name and sharing can. Staff cannot edit
      your entry.
- [ ] Your entry is on the pool table only when shared with everyone (the
      default is link-only). It never appears on `/predictions/`.
- [ ] The pool ranks members and models together, with the committee-seed
      baseline unranked beside them. After the semifinals are set it lists
      paths to win, with clinched, eliminated or alive for each entry.
- [ ] Check the entry form and pool at 360 px.

## 31. Smaller leaderboard and team page changes (#579, #580, #581, #582, #583)

- [ ] Leaderboard conference and division filters constrain each other: picking
      a division limits the conferences, and the reverse.
- [ ] The conference filter has a **Power 4** option on team and player boards
      and in their exports.
- [ ] The team page reads yards allowed and plays per game.
- [ ] Yards per kick return and per punt return appear on team leaderboards.
- [ ] In the ranking builder, prior weight and fade-out show only for the prior
      season modes that use them.

## 32. Feature toggles (#585)

Needs staff access to *Core → Site settings* in the admin
([`runtime-settings.md`](runtime-settings.md)). Check each toggle with its
feature page open in a second window. The toggles are `FEATURE_FORUM`,
`_MODEL_COMMENTS`, `_WEBHOOKS`, `_SHARE_IMAGES`, `_NOTIFICATIONS`, `_EXPORTS`,
`_BACKTEST`, `_SIMULATION`, `_GROUP_POLL`, `_BRACKETS`, `_GAME_EFFICIENCY` and
`_RANKING_MANUAL`, `_POINTS`, `_FORMULA`, `_STAGES`, `_CONSENSUS`, `_ADJUSTED`.

- [ ] The admin lists every toggle with its source (environment, database or
      default). A value set by an environment variable shows read-only.
- [ ] Defaults: everything is on except `FEATURE_GAME_EFFICIENCY` and
      `FEATURE_PLAYER_STATS`. With
      `INSTANCE_PROFILE=public`, webhooks, backtest and simulation default to
      off.
- [ ] With `FEATURE_PLAYER_STATS` off: `/leaderboards/players/`, its export and a
      player profile answer 404, the team page has no Players section, the team
      leaderboard has no Players tab, and search finds only teams. Turn it on and
      they return, with any player data stored earlier.
- [ ] With `FEATURE_PLAYER_STATS` off, a sync run makes no `/roster`,
      `/stats/player/season` or `/games/players` call (check */ops/api-calls/*).
- [ ] Turn **forum** off: `/forum/` and its pages answer 404, the nav link and
      the "Discuss in the forum" links disappear. Posts are still there when
      you turn it back on.
- [ ] Turn **model comments** off: the comment form and thread vanish from model
      pages. Old comments return when it is back on.
- [ ] Turn **webhooks** off: `/ops/webhooks/` answers 404 and the link goes. A
      queued delivery waits, then goes out when it is back on.
- [ ] Turn **share images** off: "Share as an image" is gone from rankings,
      scorecards and brackets, and the image URLs answer 404.
- [ ] Turn **notifications** off: the bell and inbox are gone (404) and no new
      notification is stored. Old ones return when it is back on.
- [ ] Turn **exports** off: CSV, JSON, Excel and Reddit links and URLs are gone
      from leaderboards, rankings and game logs.
- [ ] Turn **backtest**, **simulation**, **group poll** and **brackets** off one
      at a time: its buttons and pages go (404) and everything else works.
      Brackets off also hides the pool and the entry form.
- [ ] Turn a **ranking type** off (for example hand-ordered): its create and
      preview pages answer 404 and its button is hidden. Existing rankings of
      that type still open and edit, and forking one still works. The default
      weighted builder never turns off.
- [ ] An environment variable beats the admin value. An empty variable counts as
      unset.
- [ ] Predictive models, picks, locking and grading stay on with every toggle
      off.
- [ ] Check the admin page at 360 px.

## 33. Per-game efficiency stats (#578)

Off by default because it spends CFBD quota (one call per FBS-vs-FBS game, about
700 a season). Read [`game-efficiency.md`](game-efficiency.md) first. Needs a
CFBD key with spare quota, one synced season and a recorded real response
(the response shape was never checked against one).

- [ ] With `FEATURE_GAME_EFFICIENCY` off, the `game_advanced` resource makes no
      CFBD calls. A ranking of PPA or success rate with *Last N games* or
      *FBS only* lists those stats as unavailable, as before.
- [ ] Record one `/game/box/advanced` response with the CFBD recorder and check
      it against the parser's assumptions (`teams.ppa`, `successRates`,
      `explosiveness`, `havoc`, and that a team's havoc entry is what its
      defense created). File an issue for any mismatch.
- [ ] Turn it on with a small `GAME_EFFICIENCY_MAX_CALLS_PER_RUN` (say 5). In the
      backfill wizard (`/ops/sync/`) tick only `game_advanced` for one season. It
      shows 0 estimated calls. The run makes at most 5 calls and the quota panel
      on `/ops/` agrees.
- [ ] Run it again: games that have counts are skipped, and a run with nothing
      new reports no rows written.
- [ ] Build a ranking with PPA, success rate or explosiveness, turn on *Last N
      games* or *FBS only*, and preview. The stat is no longer unavailable and
      the "games counted" figure shows.
- [ ] An earlier as-of week uses only games before that week's first kickoff.
      Recency weighting changes the result.
- [ ] Turn the toggle off again: stored counts keep working and a locked model's
      picks do not change.
- [ ] Opponent-adjusted stats (`adj_`) are still unavailable with a game filter.
- [ ] Quota: the monthly total matches the estimate in the doc (about 45 to 65
      calls a week in season).
- [ ] Seeding a snapshot with the toggle on loads the per-game rows with zero
      CFBD calls.
- [ ] Check the ranking page at 360 px.

## 34. Recipe export and import (#599)

**Seeded:** the demo rankings include a weighted, a formula, a game-points and a
multi-step ranking to export.

- [ ] On a weighted ranking's page, **Download recipe** saves a `.recipe.json`
      file that opens as readable JSON.
- [ ] The link is missing on a hand-ordered, consensus or adjusted ranking, and
      `/r/<slug>/recipe/` for one answers 404.
- [ ] **Import a recipe** (Rankings page and new-ranking page): upload the file;
      you land on a new link-only ranking you own with the same results.
- [ ] Do the same for a formula, a game-points and a multi-step ranking.
- [ ] Paste the JSON instead of uploading it. Edit a stat name to `team.nope`
      and import: the page lists the unknown stat and keeps your text.
- [ ] A file over 64 KB, or one that is not JSON, is refused with a message.
- [ ] Check the import page at 360 px.

## 35. Builder without page reloads (#748, #750)

- [ ] In the stat-weight builder, adding or removing a stat, and changing a
      weight, updates the page in place: no full reload, the scroll position and
      the other fields stay, and the live top 25 refreshes.
- [ ] Focus moves to the new row after an add and to the section heading after
      a remove.
- [ ] Repeat in the game-points builder (rules) and the multi-step builder
      (stages, terms). Repeat with JavaScript off: each action is a full-page
      submit and still works.
- [ ] Saving still works after in-place edits (Enter in a field, and the Save
      button).
- [ ] Check at 360 px.

## 36. Try before you save (#751)

**Seeded:** any member. Start from `/rankings/new/`.

- [ ] Under the live top 25, **Agreement with the polls** shows the rank
      correlation and how many of the poll's top 25 are in your top 25. It
      changes as the recipe changes.
- [ ] **Backtest the latest season** and **Backtest the last 3 seasons** open a
      result page that updates itself. Both say "Historical backtest, not a
      forecast". The seed has one season, so the 3-season run may be refused or
      short: check the message.
- [ ] Nothing is saved: no ranking, pick, grade or model appears afterwards.
      Another member cannot open your result. A second start while one runs, and
      eleven in an hour, are refused.
- [ ] The buttons are on the stat-weight builder only. A formula, game-points or
      multi-step builder has none.
- [ ] With `FEATURE_BACKTEST` off the buttons are gone.

## 37. How stable is this order? (#752)

**Seeded:** `demo-ava`'s `Ground game and defense`.

- [ ] In the builder, "How stable is this order?" appears under the top 25 and
      updates with the recipe.
- [ ] `/r/<slug>/stability/`, linked from a saved weighted ranking, lists each top 25
      team with Stable, Moderate or Fragile and the stat that moves it most.
- [ ] The per-stat table counts the teams that move and the teams that enter the
      top 25.
- [ ] A formula, game-points, multi-step, hand-ordered, consensus or adjusted
      ranking has no link, and its URL says it does not apply.
- [ ] With a game filter on, stats with no game-level source are left out.

## 38. Compare two models or versions (#600)

**Seeded:** `Ground Game Rater` v1 and v2, and `Win Ledger`.

- [ ] The Versions tab on a model page links to `/models/compare/?a=…&b=…`.
- [ ] Both scorecards show, the matched-games block lists who won the
      disagreements, and "What changed in the recipe" lists stats added,
      removed or re-weighted and every other option that differs.
- [ ] `?season=` limits both scorecards.
- [ ] A model you cannot open (link-only, someone else's) is refused. Anonymous
      visitors go to sign-in.
- [ ] Check at 360 px.

## 39. Stat explorer (#601)

- [ ] In the builder, a stat's name and its **About** link open
      `/stat/<key>/` in a new tab, and the builder keeps the recipe in progress.
      Stat names on a ranking page link there too.
- [ ] The page shows coverage, a histogram with its table, the best and worst
      ten, agreement with AP, Coaches and CFP, and the stats that move with it.
- [ ] `season`, `cohort` (`fbs` or `fbs_fcs`) and `week` change the numbers. A
      stat with no game-level source says so for `week`.
- [ ] Anonymous visitors go to sign-in. Check at 360 px.

## 40. BCS comparison, audit log and season replay

- [ ] `/rankings/bcs/`: choose a season, a week and one of your rankings. The
      page says it is not the official BCS standings, names missing components
      and shows each delta against the BCS-style order and the final AP.
- [ ] A model's audit log (see [`audit-log.md`](audit-log.md)) lists its lock,
      fork and missed-lock events. **Seeded:** `Ground Game Rater` and `Late
      Bloomer`.
- [ ] `uv run python manage.py replay_season` finishes with no CFBD calls and
      refuses to run outside the dev or test settings. It rewrites game rows, so
      run it on a throwaway database.

## 41. Logging settings (#739 to #747)

**Manual only.** See [`logging.md`](logging.md).

- [ ] `LOG_FORMAT=json` and `text` change the console format. A bad `LOG_LEVELS`
      entry stops the app at start with a message.
- [ ] `LOG_LEVELS=stats.sync=DEBUG` raises one logger only.
- [ ] `LOG_SQL=true` logs queries in the dev settings, and logs a warning and
      does nothing elsewhere.
- [ ] `GUNICORN_ACCESS_LOG=true` adds one line per request. A slow request and a
      5xx each log one summary line. A failed login and a lockout log a line.
- [ ] A background task run logs its start and end. No secret appears in any
      log line.
