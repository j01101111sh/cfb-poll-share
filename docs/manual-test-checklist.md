# Manual test checklist (epics E1 to E11)

Work through this in a Codespace ([`codespaces.md`](codespaces.md)). Items
marked 🔍 were not run in a real browser when they merged. Predictions
(E8 to E10) and the profile pages (E11) are in sections 11 to 14. Not covered:
the saved column default (#304) and profile links from rows (#303).

## 0. Codespace setup

- [ ] Create a 4-core codespace, optionally with the `CFBD_API_KEY` secret.
- [ ] Run `cfbup`, then open port 8000. No 400
      or CSRF error (otherwise check `echo $APP_BASE_URL`).
- [ ] `/healthz` and `/readyz` answer 200.

## 1. First-admin setup (E4-03)

- [ ] `/` redirects to `/setup/`.
- [ ] A wrong token is refused. The printed token plus a username and password
      signs you in, and `/setup/` then answers 404.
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
- [ ] Non-staff and anonymous visitors get 404 on `/ops/`.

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
