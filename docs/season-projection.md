# Rest-of-season projection

The Picks tab of a model's page links to **See the rest-of-season projection**
(`/models/<slug>/projection/`). It shows, for every FBS team, the record so
far, expected final wins, the chance of bowl eligibility (6 or more wins), the
chance of an undefeated regular season and the chance of winning the conference
race. The decision behind it is
[ADR 0012](adr/0012-provisional-probabilities-in-season-projections.md).

## A projection is not a pick

The win probabilities are *provisional*: the model has not locked them. A
projection is stored in its own table (`SeasonProjection`) and creates no
`Pick`, no grade and no leaderboard entry. It never locks the model. The page
says so, and shows when it was computed and which games it could see.

## How it is computed

1. Teams are scored once, from games that kicked off before the run's
   `as_of` moment (`predictions/services/game_estimates.py`, which reuses
   `team_scores`). Nothing after `as_of` can reach a rating.
2. Each unplayed, non-cancelled regular-season game is forecast from those
   frozen ratings with the model's `k`, `sigma` and home-field advantage
   (ADR 0006). Neutral sites get no home-field advantage.
3. The rest of the season is played 5,000 times with a seeded
   `random.Random`. The default seed is 502, and the seed and run count are
   stored, so a run is reproducible.
4. Completed games count as facts in the standings.

Odds are measured over the runs. **Conference race** is the chance of the best
conference win percentage; ties share the odds equally, and divisions and
title games are not modeled.

## Limits

- Ratings do not move during the simulated season, so odds are tighter than
  real life, especially early on.
- A game where either team has no rating (for example in week 1) is left out
  and counted. A team with such games has no undefeated odds, and its bowl odds
  carry a `+` because they are a lower bound.
- Games against lower-division teams are not stored, so they are not counted.

## Running it

The page only reads the cached result. The model's owner presses **Recompute
projection**, which queues the `predictions.tasks.project_season` task
(`project_season(model_id, season)`). It reads the database only, so it costs
no CFBD calls. Only the owner may start a run; any signed-in member may read it.
