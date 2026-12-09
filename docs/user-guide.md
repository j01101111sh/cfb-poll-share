# User guide

This guide is for members of an instance. It explains what each page shows and
how the numbers are made, in plain words, because a leaderboard is only fun if
you can trust it. The pages are described from the top of the site down:
leaderboards, rankings you build yourself, and predictive models that are
graded against Vegas and the polls.

All screenshots use invented demo data (see [images/README.md](images/README.md)).
Every page works at 360 px wide, so you can use it on a phone.

Hosting the instance, syncing data and operations are covered elsewhere: see the
[README](../README.md) and [operations-dashboard.md](operations-dashboard.md).

## 1. Getting in

You sign in at `/accounts/login/`. New members arrive through an invite link, or
through `/accounts/signup/` when the host has opened registration. Most pages
need a signed-in member. Team and player profiles, leaderboards and the matchup
page only read the stored data and never trigger a download from CollegeFootballData
(CFBD); page views cost no API calls.

## 2. Leaderboards

<p><img src="images/leaderboards-desktop.png" alt="Team leaderboard, desktop" width="640"> <img src="images/leaderboards-mobile.png" alt="Team leaderboard, 360 px phone" width="180"></p>

`/leaderboards/` ranks teams on one stat at a time, and `/leaderboards/players/`
ranks players. A Teams / Players switch sits above the tabs.

- **Tabs** group stats: offense, defense, special teams, efficiency, scoring and
  record for teams; passing, rushing, receiving, defense, kicking, punting and
  returns for players. Use **Rank by** to pick any stat in the tab.
- **Rank 1 is always the best.** For a stat where lower is better (points
  allowed, turnovers) rank 1 is the lowest value. Ties share a rank and the next
  rank is skipped (1, 2, 2, 4). The sort arrow only changes the listing order,
  never the ranks.
- **Percentile** is 0 for the worst in the group and 100 for the best, again
  with polarity applied.
- **Derived stats** such as yards per game, points per game, scoring margin and
  the net stats (a team's number minus what it allows) are calculated from the
  stored totals, and rank like any other stat.
- **Filters:** season, conference, and division (FBS by default, FCS or both).
  Filters stay in the address, so you can share the link.
- **Row drawer and columns:** the row drawer holds the stats that do not fit
  on a phone. The column picker saves your choice.
- **Search** in the header finds teams and players, forgiving small typos.
- **Downloads:** each leaderboard offers **CSV** and **JSON** links that keep your
  filters ([exports.md](exports.md)).

### Qualifiers: why a team can be missing

A rate (yards per play, completion percentage) is meaningless on a tiny sample.
Each rate stat therefore has a **minimum**, shown as "Minimum plays", "Minimum
attempts" and so on, and teams or players below it are left out of the ranking.

- The default is a full-season sample, scaled down early in the season. If the
  busiest team has played six of twelve games, a 100-attempt minimum becomes 50.
- Type your own number in the box. 0 turns the minimum off.
- Tick **Show teams below the minimum** to see everyone. They are listed after
  the qualified rows, with a dash instead of a rank or percentile, and they do
  not affect anyone else's rank.
- Counting stats such as total yards have no minimum.

Details: [leaderboards.md](leaderboards.md).

## 3. Rankings you build

A ranking is a recipe: pick some stats, say how much each one matters, and the
site scores every team. Rankings are listed at `/rankings/`.

<p><img src="images/ranking-gallery-desktop.png" alt="Rankings gallery, desktop" width="640"> <img src="images/ranking-gallery-mobile.png" alt="Rankings gallery, 360 px phone" width="180"></p>

### The builder

<p><img src="images/ranking-builder-desktop.png" alt="Ranking builder, desktop" width="640"> <img src="images/ranking-builder-mobile.png" alt="Ranking builder, 360 px phone" width="180"></p>

Start at `/rankings/new/`, optionally from a **starter template**. Choose a
title, season, which teams to rank (FBS, FBS and FCS, or one conference) and the
stats. A preview of the top 25 updates as you type. It saves nothing.

**Normalization.** Stats are in different units, so each one is first put on a
common scale across the teams being ranked.

| Method | What it does | When to use it |
| --- | --- | --- |
| Z-score | Distance from the average, in standard deviations. A team 1.0 above average scores +1. | Keeps the size of gaps: a team far ahead of the pack gets credit for that. |
| Percentile | 0 to 100 by position in the list. | Ignores gaps, so one freak value cannot dominate. |

A stat where every team has the same value has no spread, so it adds nothing.
The builder warns you.

**Polarity.** Each stat knows whether higher or lower is better. Lower is better
for points allowed, so the site flips it before weighting. A higher score always
means a better team.

**Weights.** Give each stat a weight from 0.0001 to 100. Only the proportions
matter: weights 1 and 3 are the same as 25% and 75%. The builder shows the
percentage each stat ends up with. A team's score is the weighted sum of its
normalized stats, and the results page shows each stat's contribution.

**Missing values.** Choose what happens to a team missing a stat: leave the team
out (the default), score it as average, or score it as the worst in the group.

**Warnings.** The builder tells you when your recipe double counts or hides
itself, and still lets you save:

- two stats from the **same family** (for example two passing-efficiency stats),
- two stats that move almost together (correlation of 0.9 or more),
- a stat and its **own inverse**, which cancel out,
- a stat that **under 80%** of the teams have.

You cannot save a recipe that lists a stat twice or whose weights add up to
zero.

**Hand-ordered rankings.** If you would rather rank by gut, `/rankings/new/manual/`
lets you order up to 25 teams for one week, with a note for each. It looks and
shares like any other ranking. See [manual-rankings.md](manual-rankings.md). To merge polls, rankings and computer ratings into one list, see [consensus-rankings.md](consensus-rankings.md). To compare a rebuilt BCS-style composite with a ranking and the final polls, see [bcs-comparison.md](bcs-comparison.md).

**Game-points rankings.** `/rankings/new/points/` lets you write rules such as
"win: 3 points" or "more yards than the opponent: 1 point"; each team earns
points game by game and is ranked by its average or total. See
[game-points-rankings.md](game-points-rankings.md).

**Playoff brackets.** A predictive model can pick every game of the playoff before the first kickoff, then be graded as games finish. See [playoff-brackets.md](playoff-brackets.md).

**Multi-step rankings.** `/rankings/new/stages/` builds a ranking in steps: rank
every team on offense, rank every team on defense, then combine the two. Each
stage is scored on its own and you can see every stage's top teams. See
[multi-step-rankings.md](multi-step-rankings.md).

### Results

<p><img src="images/ranking-results-desktop.png" alt="Ranking results, desktop" width="640"> <img src="images/ranking-results-mobile.png" alt="Ranking results, 360 px phone" width="180"></p>

A ranking opens at `/r/<slug>/`. This address is permanent: it survives a rename
and keeps the selectors in the link, so what you paste is what others see.

- Choose a **poll** (AP, Coaches or CFP) and a **week**. Each team shows how far
  you rate it above or below that poll: ▲ means your ranking is higher than the
  poll, ▼ lower, NR means the poll was out and left the team unranked, and a dash
  means no poll that week.
- The latest week uses season-to-date stats. An **earlier week uses only the
  games played before that week**, so it shows what the ranking would have said
  at the time. Week 1 has no earlier games, so it ranks nothing. A stat with no
  game-by-game source (such as yards allowed) is listed as unavailable for as-of
  weeks, and the other weights are rescaled.
- Open a row to see the bars of what each stat contributed.
- **Copy link**, download **CSV** or **JSON**, an **Excel** file, or a **Reddit
  post** table ([exports.md](exports.md), [export-excel-reddit.md](export-excel-reddit.md)).

### Visibility, editing and forking

| Setting | Meaning |
| --- | --- |
| Everyone on this instance | Listed in the gallery and in search for signed-in members. |
| Only people with the link | Opens for any signed-in member who has the link, but is never listed. |

- Only the **owner** can edit or delete a ranking. Staff can hide a ranking that
  breaks the rules, which closes it to everyone but its owner and staff.
- **Fork** copies someone else's recipe into your own account, link-only, with
  credit to the original. The original's fork count goes up. Edit your copy as
  you like.
- If an owner deletes their account, their rankings stay and show "Former member".

Details: [ranking-builder.md](ranking-builder.md), [scoring.md](scoring.md),
[ranking-access.md](ranking-access.md), [ranking-gallery.md](ranking-gallery.md).

## 4. Team and player pages, and matchups

- `/teams/<id>/` shows a team's season: record, latest poll ranks, percentile
  bars against the FBS, a weekly trend, a game log and the roster.
- `/players/<id>/` shows one player's season the same way.
- `/matchup/` compares two teams stat by stat. The longer bar is always the
  better one, whatever the stat's polarity. Pick a predictive model to see its
  projection for the pairing.

## 5. Predictive models

A ranking says who is good. A **predictive model** commits to forecasts before
the games are played, and the site grades those forecasts afterwards. Nobody,
including the owner, can edit the forecasts after kickoff or tune the model with
hindsight.

### Making a model

Open one of **your own** rankings and choose **Make predictive model**. You pick
a name and the **home-field advantage (HFA)** in points (default 2.5, allowed
range -10 to 15). The form previews next week's games, labelled **Not locked**.
Nothing is stored or locked until the model's first real pick.

For each game the model compares the two teams' scores, using only games played
before that game, and turns the gap into a predicted margin:

`margin = k × (home score − away score) + HFA` (HFA is 0 at a neutral site)

- **k** converts your ranking's score into points. It is fitted once on earlier
  seasons, or set to a default (10 for z-score rankings, 0.35 for percentile
  ones) while there are fewer than 200 earlier games.
- **HFA** is the home edge you chose.
- The win probability follows from the margin with a normal curve whose spread
  is **sigma**, again fitted or defaulted (13.5 points).

If either team cannot be scored (for example in week 1) the model makes no pick
for that game, and says why. Details and a worked example:
[ADR 0006](adr/0006-composite-to-margin-and-win-probability.md), [picks.md](picks.md).

### Locking and immutability

A pick is **locked by being created**, and it can only be created before
kickoff, in a window that opens an hour before (the host can change this).
A background sweep makes the picks; if the worker was down and the window
closes, the game is recorded as a **missed lock** and is left out of grading, so
a model never gets a late pick.

After its first pick the model is **locked**: the recipe, HFA, k and sigma can no
longer change. This is enforced in the database, not only on the page. Name,
description and visibility stay editable. Each forecast keeps the data it used
(including the Vegas line and poll ranks known at lock time), so it can be
audited at `/models/<slug>/`.

Schedules change. A game that is cancelled or removed voids its pick. A game
moved a day or more later also voids it, and the model locks again for the new
date. Voided picks are kept on record but never graded
([schedule-changes.md](schedule-changes.md), [lock-sweep.md](lock-sweep.md)).

A model only predicts games that kick off after it was created. Nothing is
back-filled into its forward record. For how a recipe would have done in past
seasons, the host can run a **backtest**, which is kept apart and never counts
toward the leaderboard ([backtests.md](backtests.md)).

### Forking a model

To change a locked model, use **Fork as v{n+1}** on its page (owners only). The
fork is a new, unlocked model with its own record that starts from its creation.
The old version keeps tracking, and the page lists every version. Only the
owner of a ranking can make a model from it, so to predict from someone else's
ranking, fork the ranking first.

### Reading a model's scorecard

`/models/<slug>/` shows the scorecard, with a season filter. Every number that
is compared with a baseline uses the same games for both.

| Metric | Meaning |
| --- | --- |
| Straight-up (SU) accuracy | Share of games where the model picked the winner. |
| Close-game SU | SU accuracy where the lock-time spread was 7 points or less. Close games are the hard ones. |
| Vegas disagreement record | Wins and losses on games where the model picked the other side from the Vegas favorite. This is where a model earns its keep. |
| Brier score | Average squared error of the win probability. Lower is better. Always saying 50% scores 0.25. |
| Log loss | Like Brier, but it punishes confident misses harder. Lower is better. |
| Margin error | Average gap between predicted and actual margin, in points. |

Brier, log loss and margin error need a probability or margin, so they can cover
fewer games than SU accuracy ([evaluation-metrics.md](evaluation-metrics.md)).

**Baselines.** The model is held up against three simple pickers:

- **Vegas:** the consensus favorite from the line as of lock time. A pick'em
  line or a missing line is no call.
- **AP** and **CFP:** the higher-ranked team in the latest poll known before
  kickoff (CFP only for the game's own week). Ranked beats unranked.

**Matched subsets.** A baseline does not make a call on every game. The model is
therefore compared only on the games where that baseline also made a call, and
both are scored on exactly those games. When a tile says "+0.100 vs Vegas (20
matched)", the model beat the Vegas favorite by ten percentage points over those
20 games. The "matched n" is shown so you can see how thin the evidence is.
Details: [baseline-grading.md](baseline-grading.md).

The page also has a chart of running accuracy by week for the model, the Vegas
favorite and the AP favorite ([accuracy-chart.md](accuracy-chart.md)), a list of
upcoming and locked picks ([upcoming-picks.md](upcoming-picks.md)) and a graded
game log you can filter and download ([game-log.md](game-log.md)).

### The predictive leaderboard

`/predictions/` ranks owners by their best qualifying public model, one row per
owner. It is the explainer's subject, so read [predictive-leaderboard.md](predictive-leaderboard.md)
for the exact rules. In short:

- **Two orderings, because no single number is fair.** *SU accuracy* is the
  simple one, but models pick different games, so it can reward a model that
  happened to face an easy slate. *SU versus Vegas* compares the model with the
  Vegas favorite on the same games, which cancels out slate difficulty, but it
  uses only the matched games, so read it together with the matched n.
- **Provisional.** A model needs a minimum number of graded games (10 on a
  friends instance, 25 on a public one) to be ranked. Owners below it are listed
  under Provisional, never mixed into the ranking.
- Only models set to "Everyone on this instance" appear. Link-only models never
  do. Pick a season or all seasons.

## 6. Account basics

`/accounts/profile/` has your details and account deletion. Password changes are
at `/accounts/password/change/`. If you forget your password, ask staff for a
reset link. Deleting your account keeps your rankings, shown as "Former member".
