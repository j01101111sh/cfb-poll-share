"""Counts shared by the season and weekly result summaries."""

from django.db import models


class ResultCounts(models.Model):
    """Abstract counts of graded results, the same shape for a season or a week.

    Everything is a plain count so rows can be summed (a season is the sum of
    its weeks) and rates are computed on read. Each baseline has its own matched
    subset: only games where the baseline made a call, so the model and the
    baseline are compared on identical games. ``excluded`` counts results that
    do not count (no pick, missed lock, voided).
    """

    graded = models.PositiveIntegerField(default=0)
    su_correct = models.PositiveIntegerField(default=0)
    close_graded = models.PositiveIntegerField(default=0)
    close_su_correct = models.PositiveIntegerField(default=0)
    excluded = models.PositiveIntegerField(default=0)
    # Games where the model disagreed with the Vegas favorite, and who won.
    vegas_disagree_games = models.PositiveIntegerField(default=0)
    vegas_disagree_model_won = models.PositiveIntegerField(default=0)
    # Matched subsets: games where the baseline made a call.
    vegas_games = models.PositiveIntegerField(default=0)
    vegas_model_correct = models.PositiveIntegerField(default=0)
    vegas_baseline_correct = models.PositiveIntegerField(default=0)
    ap_games = models.PositiveIntegerField(default=0)
    ap_model_correct = models.PositiveIntegerField(default=0)
    ap_baseline_correct = models.PositiveIntegerField(default=0)
    cfp_games = models.PositiveIntegerField(default=0)
    cfp_model_correct = models.PositiveIntegerField(default=0)
    cfp_baseline_correct = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Abstract: concrete summaries add their own keys."""

        abstract = True
