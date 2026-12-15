# Manual test checklist

Work through this in a Codespace ([`codespaces.md`](codespaces.md)). Items
marked 🔍 were not run in a real browser when they merged. Predictions
(E8 to E10) and the profile pages (E11) are in sections 11 to 14. Later
features (forum, comments, favorites, comparisons, simulations, slate, images,
opponent-adjusted stats, notifications, group poll, webhooks, saved views,
bracket pool, small leaderboard and team page changes) are in sections 15 to 31.
Feature toggles and per-game efficiency stats are in sections 32 and 33.
Not covered: the saved column default (#304) and profile links from rows (#303).

## 0. Codespace setup

- [ ] Create a 4-core codespace, optionally with the `CFBD_API_KEY` secret.
- [ ] Run `cfbup`, then open port 8000. No 400
      or CSRF error (otherwise check `echo $APP_BASE_URL`).
- [ ] `/healthz` and `/readyz` answer 200.

## 1. First-admin setup (E4-03)

- [ ] `/` redirects to `/setup/`.
- [ ] A wrong token is refused. The printed token plus a username and password
      signs you in and lands on the ops dashboard (`/ops/`), and `/setup/`
      then answers 404.
- [ ] Restarting `cfbweb` prints no new token.

## 2. Accounts, invites and rate limit (E4, #314)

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

- [ ] `/rankings/new/` and `?template=` for each starter.
- [ ] Add and remove stats (full-page submits), weight slider (0.0001 to 100).
- [ ] Preview updates without saving (htmx POST to `/rankings/preview/`).
- [ ] Enter in a field saves. Check the 360 px layout.
- [ ] Edit your own ranking (owner only, staff gets 403). It changes in place.

## 8. Results, poll deltas and as-of weeks (E7-06, #316) 🔍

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

- [ ] `/rankings/`: anonymous redirects to login. Members see public rankings.
- [ ] A link-only ranking opens by link but is not in the gallery or search.
- [ ] Fork someone else's ranking: it starts link-only, credits the original,
      and the original's fork count rises.
- [ ] Staff hides a ranking: everyone but owner and staff gets 403.

## 10. Permalinks (E7-08) 🔍

- [ ] `/r/<slug>/` is canonical and survives a rename.
- [ ] `/rankings/<slug>/?week=…` redirects permanently and keeps the query.
- [ ] `?poll=ap&week=10` reproduces the view. Bad values fall back to defaults.
- [ ] Copy link copies a URL built from `APP_BASE_URL`, updates when the
      selectors change, and works in another signed-in browser.

## 11. Predictive models (E8) 🔍

Needs a ranking you own, a synced season with upcoming games, and the worker
and scheduler running (or `lock_sweep` run by hand).

- [ ] On your own ranking, **Make predictive model** opens
      `/rankings/<slug>/make-predictive/`. The preview says **Not locked**.
      Another member's ranking offers no such button (fork it first).
- [ ] HFA outside -10 to 15 is refused. Submit creates `<name>-v1`, link-only.
- [ ] Before the lock window, `/models/<slug>/picks/` shows provisional rows
      with a countdown. After the sweep inside the window, they show a lock
      icon and the time made.
- [ ] The locked model's page shows no edit control for the recipe. **Fork as
      v2** (owner only) makes an unlocked copy. Staff and others get 403.
- [ ] Cancel or move a game in the admin and run the sweep. The pick is voided
      and a moved game locks again for the new date.
- [ ] The ops dashboard lock panel lists the sweep and any missed locks.

## 12. Grading and the scorecard (E9, E10) 🔍

- [ ] After a game finishes and a sync runs, the model page shows SU, close-game
      and Vegas-disagreement tiles beside Vegas, AP and CFP on matched games.
- [ ] The accuracy chart and the table under it agree. Check it at 360 px.
- [ ] `/models/<slug>/games/` filters by week, result, close games and Vegas
      disagreements. Not-graded games list a reason.
- [ ] CSV and JSON links on the game log carry the filters.
- [ ] Changing the season filter changes every tile.

## 13. Predictive leaderboard (E10-04)

- [ ] `/predictions/` needs sign-in. Order by **SU accuracy** and by **SU
      versus Vegas**. Each row shows its matched n.
- [ ] An owner below the minimum graded games appears under **Provisional**.
- [ ] A link-only model is absent. Expanding a row lists other versions.

## 14. Profiles, matchup and exports (E11)

- [ ] `/teams/<id>/` and `/players/<id>/`: bars, trend (stat switch works
      without JavaScript), game log, roster links. Player names on leaderboards
      open the profile.
- [ ] `/matchup/`: pick two teams and a site. The address holds every option.
      A model adds a projection.
- [ ] Exports from leaderboards, a ranking, a game log and a team log download.
      A ranking also offers Excel and a Reddit post.
- [ ] `/` shows the home page.

## 15. Forum (#479, #541, #542)

Needs two accounts (use a private window for the second) and one staff account.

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

- [ ] On another member's model page, post a comment and a reply. A reply to a
      reply is not offered. HTML shows as text.
- [ ] As the owner, turn comments off and on. Existing comments stay, and the
      form disappears while off. This works on a locked model.
- [ ] Owner hides a comment (marked Hidden to them, gone for others), shows it
      again, then deletes one with a reply.
- [ ] A second member reports a comment once. The owner sees the count.
- [ ] The eleventh comment inside 10 minutes is refused.
- [ ] Anonymous visitors see no comments.

## 17. Favorites and the personal home page (#497)

- [ ] **Pin team**, **Pin \<conference\>** (team page) and **Pin model**
      (model page). Pinning twice does nothing wrong. Repeat with JS off.
- [ ] `/` while signed in shows Pins, Upcoming games, Your models and New from
      the group. A pinned model's *locked* pick shows under an upcoming game;
      an unlocked one shows none.
- [ ] A 26th pin of one kind is refused.
- [ ] Another member and anonymous visitors never see your pins.
- [ ] Unpin everything: the plain home page returns. Check at 360 px.

## 18. Compare two rankings (#493)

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

- [ ] On a model page, **See the rest-of-season projection** opens
      `/models/<slug>/projection/`. Before a run, it says nothing is computed.
- [ ] As the owner, **Recompute projection**. With the worker running it
      finishes. Expected wins, bowl, undefeated and conference odds appear,
      with the "provisional, not a pick" note and the as-of time.
- [ ] Another member can read it but has no Recompute button.
- [ ] No pick, grade or lock appears on the model afterwards.

## 20. Simulate as of a past week and backtests (#521, #500)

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

- [ ] On a model with graded picks, the scorecard shows an against-the-spread
      record, the calibration chart (with its table) and best and worst calls.
- [ ] Check the chart and table at 360 px.

## 22. Game page and team profile additions (#557, #550, #552, #556)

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

- [ ] `/predictions/week/` redirects to the next week with a game to play.
- [ ] `/predictions/week/<n>/` lists each game with the Vegas favorite,
      home/away vote count, model consensus and each model's locked pick.
      Provisional, voided and link-only models (other people's) never appear.
- [ ] `season`, `part` and `view=disagreements` filter the list and keep the
      recap totals for the whole week. Each game links to its game page.
- [ ] After final scores sync, picks show right or wrong and the recap lists
      the games that split the models. Check at 360 px.

## 25. Share images and opponent-adjusted stats (#496, #501)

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

Needs two accounts and one staff account.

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

Staff only. Use a throwaway Discord, Slack or ntfy URL.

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

- [ ] On a team or player leaderboard, open **Columns**, set filters and
      columns, and use **Save this view**.
- [ ] The account menu lists it. Opening it restores the tab, filters and
      columns.
- [ ] `/leaderboards/views/` renames and deletes. A duplicate name
      (any case) and a 51st view are refused.
- [ ] Another member cannot see or open your view (404). Anonymous visitors
      are sent to sign-in.

## 30. Human brackets and the pool (#503)

Needs a playoff field with picks open (before the first kickoff) and a second
account.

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
