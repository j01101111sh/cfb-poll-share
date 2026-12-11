"""Tests for the evaluation metrics (E9-03)."""

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from predictions.services.metrics import (
    GradedPick,
    ats_record,
    brier_score,
    calibration_buckets,
    close_game_accuracy,
    log_loss,
    margin_mae,
    straight_up_accuracy,
    vegas_disagreement_record,
    vegas_favorite_is_home,
)


def pick(
    pick_home: bool,
    margin: float,
    p: float | None = None,
    predicted: float | None = None,
    spread: float | None = None,
) -> GradedPick:
    """Build a graded pick with short argument names."""
    return GradedPick(
        pick_home=pick_home,
        actual_home_margin=margin,
        home_win_probability=p,
        predicted_margin=predicted,
        spread=spread,
    )


def test_su_accuracy_counts_correct_over_graded() -> None:
    """Two of three picks are right, and the sample size is three."""
    result = straight_up_accuracy([pick(True, 3), pick(False, -10), pick(True, -7)])
    assert result.value == pytest.approx(2 / 3)
    assert result.n == 3


def test_empty_metrics_have_no_value_and_zero_n() -> None:
    """No eligible picks gives None, never a misleading zero."""
    for metric in (
        straight_up_accuracy,
        close_game_accuracy,
        brier_score,
        log_loss,
        margin_mae,
    ):
        result = metric([])
        assert result.value is None
        assert result.n == 0
    assert vegas_disagreement_record([]).n == 0


def test_close_game_boundary_is_inclusive_and_sign_agnostic() -> None:
    """Spreads of exactly 7 and -7 are close; 7.5 and a missing spread are not."""
    picks = [
        pick(True, 3, spread=-7.0),
        pick(False, -3, spread=7.0),
        pick(True, -3, spread=-7.5),
        pick(True, 3, spread=None),
    ]
    result = close_game_accuracy(picks)
    assert result.n == 2
    assert result.value == pytest.approx(1.0)


def test_vegas_favorite_direction() -> None:
    """Negative spread favors home, positive favors away, zero is a pick'em."""
    assert vegas_favorite_is_home(-3.5) is True
    assert vegas_favorite_is_home(3.5) is False
    assert vegas_favorite_is_home(0.0) is None


def test_vegas_disagreement_record() -> None:
    """Only games where the pick opposes the favorite count."""
    picks = [
        pick(False, -4, spread=-6.0),  # home favored, picked away, away won: win
        pick(False, 4, spread=-6.0),  # picked away, home won: loss
        pick(True, 4, spread=-6.0),  # agrees with Vegas: ignored
        pick(True, 9, spread=3.0),  # away favored, picked home, home won: win
        pick(True, 9, spread=0.0),  # pick'em: ignored
        pick(True, 9, spread=None),  # no line: ignored
    ]
    record = vegas_disagreement_record(picks)
    assert (record.wins, record.losses, record.n) == (2, 1, 3)


def test_brier_known_values() -> None:
    """A 0.5 guess scores 0.25 and a confident hit scores near zero."""
    assert brier_score([pick(True, 3, p=0.5)]).value == pytest.approx(0.25)
    result = brier_score([pick(True, 3, p=0.9), pick(False, -3, p=0.2)])
    assert result.value == pytest.approx((0.01 + 0.04) / 2)


def test_probability_metrics_skip_picks_without_probability() -> None:
    """Only picks with a probability count toward n."""
    picks = [pick(True, 3, p=0.8), pick(True, 3)]
    assert brier_score(picks).n == 1
    assert log_loss(picks).n == 1


def test_log_loss_known_value_and_clipping() -> None:
    """Log loss matches the formula, and a confident miss stays finite."""
    result = log_loss([pick(True, 3, p=0.8), pick(False, -3, p=0.3)])
    assert result.value == pytest.approx(-(math.log(0.8) + math.log(0.7)) / 2)
    worst = log_loss([pick(True, -3, p=1.0)])
    assert worst.value is not None
    assert math.isfinite(worst.value)
    assert worst.value == pytest.approx(-math.log(1e-15), rel=1e-3)


def test_log_loss_rejects_bad_epsilon() -> None:
    """An epsilon outside (0, 0.5) is a programming error."""
    with pytest.raises(ValueError, match="epsilon"):
        log_loss([pick(True, 3, p=0.5)], epsilon=0.0)


def test_margin_mae() -> None:
    """Mean absolute error in points, only where a margin was predicted."""
    result = margin_mae(
        [pick(True, 10, predicted=7.0), pick(True, -3, predicted=4.0), pick(True, 1)]
    )
    assert result.value == pytest.approx(5.0)
    assert result.n == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"margin": 0.0},
        {"margin": math.nan},
        {"margin": 3.0, "p": 1.2},
        {"margin": 3.0, "p": math.nan},
        {"margin": 3.0, "predicted": math.inf},
        {"margin": 3.0, "spread": math.nan},
    ],
)
def test_graded_pick_rejects_invalid_values(kwargs: dict[str, float]) -> None:
    """Ties, non-finite numbers and out-of-range probabilities are refused."""
    with pytest.raises(ValueError, match="must be"):
        pick(True, **kwargs)


margins = st.floats(min_value=-80, max_value=80).filter(lambda m: m != 0)
picks_strategy = st.builds(
    GradedPick,
    pick_home=st.booleans(),
    actual_home_margin=margins,
    home_win_probability=st.one_of(st.none(), st.floats(min_value=0.0, max_value=1.0)),
    predicted_margin=st.one_of(st.none(), st.floats(min_value=-80, max_value=80)),
    spread=st.one_of(st.none(), st.floats(min_value=-60, max_value=60)),
)


@given(st.lists(picks_strategy, max_size=40))
def test_metric_bounds_and_sample_sizes(picks: list[GradedPick]) -> None:
    """Metrics stay in range and n never exceeds the number of picks."""
    su = straight_up_accuracy(picks)
    assert su.n == len(picks)
    assert su.value is None or 0.0 <= su.value <= 1.0
    close = close_game_accuracy(picks)
    assert close.n <= su.n
    assert close.value is None or 0.0 <= close.value <= 1.0
    brier = brier_score(picks)
    assert brier.value is None or 0.0 <= brier.value <= 1.0
    loss = log_loss(picks)
    assert loss.value is None or (math.isfinite(loss.value) and loss.value >= 0.0)
    mae = margin_mae(picks)
    assert mae.value is None or mae.value >= 0.0
    record = vegas_disagreement_record(picks)
    assert record.n <= su.n


@given(st.lists(picks_strategy, max_size=40))
def test_flipping_every_side_inverts_accuracy(picks: list[GradedPick]) -> None:
    """Flipping every pick turns accuracy a into 1 - a on the same games."""
    flipped = [
        GradedPick(
            pick_home=not p.pick_home,
            actual_home_margin=p.actual_home_margin,
            spread=p.spread,
        )
        for p in picks
    ]
    a = straight_up_accuracy(picks)
    b = straight_up_accuracy(flipped)
    assert a.n == b.n
    if a.value is not None and b.value is not None:
        assert a.value + b.value == pytest.approx(1.0)


def _ats(margin: float | None, spread: float | None, actual: float) -> GradedPick:
    """Build a pick with the given predicted margin, line and final margin."""
    return GradedPick(
        pick_home=(margin or 0) > 0,
        actual_home_margin=actual,
        predicted_margin=margin,
        spread=spread,
    )


def test_ats_record_counts_wins_losses_and_pushes() -> None:
    """Edge is margin + spread; the model's side wins when it covers."""
    picks = [
        _ats(10, -3, 14),  # edge +7 (home); home covers by 11: win
        _ats(10, -3, 2),  # edge +7 (home); home misses: loss
        _ats(-2, -3, -7),  # edge -5 (away vs home -3); away covers: win
        _ats(10, -3, 3),  # edge +7 (home); lands on the line: push
    ]
    record = ats_record(picks)
    assert (record.wins, record.losses, record.pushes) == (2, 1, 1)
    assert record.n == 4
    assert record.win_rate == pytest.approx(2 / 3)


def test_ats_record_leaves_out_missing_spread_or_margin_and_zero_edge() -> None:
    """No line, no margin, or agreeing exactly with the line means no ATS call."""
    picks = [_ats(10, None, 5), _ats(None, -3, 5), _ats(3, -3, 5)]
    record = ats_record(picks)
    assert record.n == 0
    assert record.win_rate is None


def test_ats_high_conviction_filter_uses_absolute_edge() -> None:
    """Only picks whose edge is at least the threshold are counted."""
    picks = [_ats(10, -3, 14), _ats(-2, -3, -7), _ats(5, -3, 9)]  # edges 7, -5, 2
    assert ats_record(picks, min_edge=3.0).n == 2
    assert ats_record(picks, min_edge=7.0).n == 1
    assert ats_record(picks, min_edge=7.0).wins == 1
    with pytest.raises(ValueError, match="negative"):
        ats_record(picks, min_edge=-1)


def _prob(probability: float | None, actual: float) -> GradedPick:
    """Build a pick with a home win probability and a final margin."""
    return GradedPick(
        pick_home=True, actual_home_margin=actual, home_win_probability=probability
    )


def test_calibration_buckets_pair_predicted_with_actual() -> None:
    """Each bucket holds its mean prediction and the share home won."""
    picks = [_prob(0.72, 3), _prob(0.78, -3), _prob(0.75, 9), _prob(None, 4)]
    buckets = calibration_buckets(picks)
    assert len(buckets) == 10
    seventies = buckets[7]
    assert (seventies.low, seventies.high, seventies.n) == (0.7, 0.8, 3)
    assert seventies.mean_predicted == pytest.approx(0.75)
    assert seventies.actual_rate == pytest.approx(2 / 3)
    assert buckets[0].n == 0
    assert buckets[0].actual_rate is None


def test_calibration_bucket_edges() -> None:
    """A probability of exactly 1 lands in the last bucket, 0 in the first."""
    buckets = calibration_buckets([_prob(1.0, 5), _prob(0.0, -5)])
    assert (buckets[0].n, buckets[9].n) == (1, 1)
    assert buckets[9].actual_rate == 1.0
    with pytest.raises(ValueError, match="at least 1"):
        calibration_buckets([], buckets=0)
