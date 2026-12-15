# Computer ratings

SP+, FPI, SRS and Elo, shown next to a ranking on its results page so a member
can see where the ranking agrees or disagrees with them. Like the AP, Coaches
and CFP polls they are **comparison baselines, never inputs**: they cannot be
chosen as a ranking component and never change a ranking's order. Only ratings
CFBD serves are stored; nothing is scraped.

`stats.services.sync_ratings.sync_ratings` is the `ratings` resource. It depends
on `games`, is not `essential` (the quota guard may pause it) and follows
[ADR 0005](adr/0005-data-model-and-stat-storage.md).

## Model

`TeamRating(season, season_type, week, system, team_season, value)` with
`first_seen_at` and `available_from`. `system` is `sp`, `fpi`, `srs` or `elo`.
Rank is not stored; it is derived by value (ties share a rank), because only SP+
and SRS publish one.

## Where the weekly series comes from

CFBD serves only the latest value of SP+, FPI and SRS (Elo takes a week, but a
run reads the latest). The weekly history is therefore our own: each run stores
one snapshot per system, labelled with the week it was read in. A run narrowed
to a week uses that week; a whole-season run uses the latest stored game that
has kicked off (a finished season gets its last postseason week; before any
game, regular-season week 0).

A snapshot is **write-once**. A later read of the same week may already include
games that came after, so rerunning the sync in the same week never rewrites a
value or `first_seen_at`.

## No lookahead

`available_from` is the moment we first stored the snapshot, never an earlier
estimate. `stats.services.ratings.release_before(season, system, lock)` returns
only snapshots stored strictly before the lock, so nothing seen after kickoff
can reach a pick. A backfilled past season is stored with today's timestamp, so
it can be shown on a ranking page but can never feed a past pick. Those values
are final, post-season ratings.

## On the results page

For the chosen poll week the page shows each system's latest snapshot labelled
at or before that week (`release_at_week`). The table gets a Δ column per system
(rating rank minus the ranking's rank, as for polls) and, in the row drawer, the
rating's rank and value. Systems with no stored snapshot are left out. Ratings
need a poll week to anchor to, so a season with no polls shows none. They are
**not** in the CSV, JSON or Excel exports or the Reddit post, because CFBD's
terms do not allow bulk sharing of its data.

## CFBD calls (quota-impact)

4 calls per run: `/ratings/sp`, `/ratings/fpi`, `/ratings/srs` and
`/ratings/elo`, each with `year=`. It runs in the weekly "finished week" step
and the postseason run, so about 4 × 4.35 ≈ 17 calls in a peak in-season month,
and 4 per backfilled season. SP+ is also read by the team stats sync for strength
of record, so that one endpoint is called twice per week (a known duplicate,
1 call, kept to leave each sync self-contained).

## Grading

SP+, FPI, SRS and Elo are graded as baselines, straight up, in the chain in
[baseline-grading.md](baseline-grading.md). The call is the higher-rated team,
so no rating-to-margin conversion is needed; margin and spread grading of
ratings is not done.

## Verified against

The response shapes come from CFBD's published client models (`TeamSP.rating`,
`TeamFPI.fpi`, `TeamSRS.rating`, `TeamElo.elo`). The fixtures
`ratings_*_example.json` are hand-written; no live recording exists yet.
