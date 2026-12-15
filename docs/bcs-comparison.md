# BCS-style comparison

`/rankings/bcs/` rebuilds the shape of the old Bowl Championship Series formula
for a stored season and week, and sets it beside one of your rankings and the
season's final AP poll. It is **not** the official BCS standings and the page
says so. There is no migration, nothing is stored and nothing calls CFBD.

## The formula

A team's score is the plain average of up to three components, each a share
between 0 and 1:

| Component | Share |
| --- | --- |
| AP Top 25 | `(26 - rank) / 25`, 0 if unranked |
| Coaches Poll | same |
| Computer | the same share for each stored rating system (SP+, FPI, SRS, Elo), averaged |

With four or more rating systems the best and worst share are dropped first, as
the BCS did with its computers. Ties go to the better poll rank, then the name.
Only the top 25 are shown.

### Approximations, named plainly

- The BCS used the Harris poll and the AP poll early on; here AP and Coaches are
  used, since Harris is not on CFBD.
- CFBD stores each poll's ranks, not its vote points, so rank points stand in for
  points over points possible.
- The original computers (Anderson and Hester, Massey, Sagarin and others) are
  not on CFBD. The ratings stored by `docs/ratings-sync.md` stand in for them.
- A component with no data for the week (no poll released, no rating snapshot) is
  left out of the average and named on the page, not counted as 0. A team a
  released poll does not rank scores 0 for that component.

## The comparison

Choose a season, a week and optionally a ranking by its link name. The table
shows each BCS-style top 25 team with its score, the chosen ranking's rank, the
final AP rank, and a delta for each. A delta is the other order's rank minus the
BCS-style rank, so `▲3` means that order rates the team three places higher. AP
rank, Coaches rank and computer share sit in the row drawer so the table fits 360
px. Teams in the ranking's top 25 but not the BCS-style top 25 are listed below.

"Final AP" is the season's last stored AP release.

A ranking must be one the member may open (403 otherwise: hidden by staff and not
yours), for the same season, and, if hand-ordered, the same week.

## No lookahead

Polls are exactly those released for the chosen week and ratings are the latest
snapshot labelled at or before it, so nothing labelled later reaches the result
(`rankings/tests/test_bcs.py::test_no_lookahead`). One honest limit: CFBD gives
only the latest ratings, so for a past season the snapshots were stored well
after the week they are labelled with (see `docs/ratings-sync.md`). The computer
share is therefore a hindsight approximation for old seasons; the page says so.
This view is not a model and does not make a pick, so the
model-integrity rules for locked models do not apply.

## CFBD terms

Poll and rating data is kept for private use on this instance. The page states
this and offers no export of the underlying data.

## Grading

The page itself is never graded. As a baseline, the BCS-style formula calls the
higher-scoring team of a game when a pick locks, using only the polls and
ratings known before the lock. See [baseline-grading.md](baseline-grading.md).
