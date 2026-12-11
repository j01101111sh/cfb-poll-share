"""Give a locked model graded picks, for ``manage.py shell -c`` in the stack.

The recorded sample season is too small for a model to score two teams before
a kickoff, so replaying it makes no picks and no scorecard (see docs/e2e.md).
This writes picks the way the lock sweep would have, one day before each
kickoff, then grades them with the real grading service. Two are right and one
is wrong, so the scorecard has something to count. Settings: the development
ones (the same as the seed command). Reads ``E2E_MODEL_SLUG`` from the
environment and prints ``seeded <n>``.
"""

import os
from datetime import timedelta

from predictions.models import Pick, PickStatus, PredictiveModel, TeamScoreSnapshot
from predictions.services.grading import grade_game
from predictions.services.lock import lock_model
from predictions.services.score_hash import final_score_hash
from stats.models import Game

PICKS_WANTED = 3

model = PredictiveModel.objects.get(slug=os.environ["E2E_MODEL_SLUG"])
lock_model(model)
assert model.source_ranking is not None
season_id = model.source_ranking.season_id
games = list(
    Game.objects.filter(season_id=season_id, completed=True, home_points__isnull=False)
    .exclude(home_points=0, away_points=0)
    .order_by("start_date")[:PICKS_WANTED]
)
for index, game in enumerate(games):
    assert game.home_points is not None
    assert game.start_date is not None
    assert game.away_points is not None
    home_won = game.home_points > game.away_points
    # The last pick goes against the result, so one of three is wrong.
    pick_home = home_won if index < PICKS_WANTED - 1 else not home_won
    locked_at = game.start_date - timedelta(days=1)
    snapshots = [
        TeamScoreSnapshot.objects.create(
            model=model,
            game=game,
            team_season=team_season,
            score=score,
            cutoff=locked_at,
        )
        for team_season, score in (
            (game.home_team_season, 1.0 if pick_home else -1.0),
            (game.away_team_season, -1.0 if pick_home else 1.0),
        )
    ]
    pick = Pick.objects.create(
        model=model,
        game=game,
        status=PickStatus.PICK,
        home_snapshot=snapshots[0],
        away_snapshot=snapshots[1],
        margin=6.0 if pick_home else -6.0,
        pick_home=pick_home,
        home_win_probability=0.7 if pick_home else 0.3,
        hfa_applied=0.0 if game.neutral_site else 2.5,
        k=1.0,
        sigma=13.0,
        params_fitted=False,
        locked_deadline=locked_at,
    )
    # created_at is set on insert; move it to just before the lock deadline.
    Pick.objects.filter(pk=pick.pk).update(created_at=locked_at)
# Grade each game directly: the queue skips a game another model's picks
# already graded at this score, which would leave this model ungraded.
for game in games:
    score_hash = final_score_hash(game)
    assert score_hash is not None
    grade_game(game, score_hash)
print(f"seeded {len(games)}")  # noqa: T201  # the caller reads this line
