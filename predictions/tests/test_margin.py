"""Tests for the composite to margin conversion (ADR 0006)."""

import pytest

from predictions.services.margin import (
    DEFAULT_HFA,
    DEFAULT_SIGMA,
    FitSample,
    MarginParameters,
    default_parameters,
    fit_parameters,
    forecast,
    predicted_margin,
    win_probability,
)
from rankings.models.ranking_config import Normalization

Z = Normalization.ZSCORE
PARAMS = MarginParameters(k=10.0, hfa=2.5, sigma=13.5, fitted=False)


def test_worked_example_home_game() -> None:
    """ADR 0006 worked example: 0.80 vs 0.20 at home is +8.5, 73.6% home."""
    result = forecast(PARAMS, 0.80, 0.20, neutral_site=False)
    assert result.margin == pytest.approx(8.5)
    assert result.home_win_probability == pytest.approx(0.7355, abs=1e-4)
    assert result.pick_home
    assert not result.toss_up


def test_worked_example_neutral_site() -> None:
    """The same teams at a neutral site lose the HFA: +6.0, 67.2% home."""
    result = forecast(PARAMS, 0.80, 0.20, neutral_site=True)
    assert result.margin == pytest.approx(6.0)
    assert result.home_win_probability == pytest.approx(0.6716, abs=1e-4)


def test_worked_example_road_favorite() -> None:
    """A better away team is favored on the road: -3.5 and 39.8% for home."""
    result = forecast(PARAMS, 0.20, 0.55, neutral_site=False)
    assert result.margin == pytest.approx(-1.0)
    flipped = forecast(PARAMS, 0.20, 0.80, neutral_site=False)
    assert flipped.margin == pytest.approx(-3.5)
    assert flipped.home_win_probability == pytest.approx(0.3977, abs=1e-4)
    assert not flipped.pick_home


def test_exact_zero_margin_is_a_toss_up_for_home() -> None:
    """A margin of exactly zero picks home at exactly 50%, flagged."""
    params = MarginParameters(k=10.0, hfa=0.0, sigma=13.5, fitted=False)
    result = forecast(params, 0.4, 0.4, neutral_site=False)
    assert result.toss_up
    assert result.pick_home
    assert result.home_win_probability == 0.5
    assert result.margin == 0.0


def test_neutral_site_zero_gap_is_a_toss_up() -> None:
    """HFA is zero at a neutral site, so equal teams tie there."""
    assert forecast(PARAMS, 1.0, 1.0, neutral_site=True).toss_up


def test_probability_is_monotonic_and_symmetric() -> None:
    """Win probability rises with margin and mirrors around zero."""
    assert win_probability(-5, 13.5) + win_probability(5, 13.5) == pytest.approx(1)
    assert win_probability(3, 13.5) < win_probability(4, 13.5)


def test_defaults_per_normalization() -> None:
    """Percentile composites get a smaller default k than z-scores."""
    z = default_parameters(Normalization.ZSCORE)
    pct = default_parameters(Normalization.PERCENTILE)
    assert z.k == 10.0
    assert pct.k < z.k
    assert z.hfa == DEFAULT_HFA
    assert z.sigma == DEFAULT_SIGMA
    assert not z.fitted


def test_invalid_parameters_rejected() -> None:
    """Non-positive k or sigma cannot be built."""
    with pytest.raises(ValueError, match="k must"):
        MarginParameters(k=0.0, hfa=2.5, sigma=13.5, fitted=False)
    with pytest.raises(ValueError, match="sigma must"):
        MarginParameters(k=1.0, hfa=2.5, sigma=0.0, fitted=False)


def _games(season: int, count: int, k: float, noise: float) -> list[FitSample]:
    """Build games whose margin is exactly ``k * gap + HFA`` plus +/- noise."""
    games = []
    for i in range(count):
        gap = (i % 20 - 10) / 10
        sign = 1 if (i // 20) % 2 else -1  # independent of the gap
        games.append(
            FitSample(
                season=season,
                home_composite=gap,
                away_composite=0.0,
                home_margin=k * gap + 2.5 + sign * noise,
                neutral_site=False,
            )
        )
    return games


def test_fit_recovers_k_and_sigma() -> None:
    """A fit on clean prior-season data recovers k and the noise level."""
    samples = _games(2023, 400, k=12.0, noise=7.0)
    params = fit_parameters(samples, target_season=2024, normalization=Z)
    assert params.fitted
    assert params.k == pytest.approx(12.0, abs=0.1)
    assert params.sigma == pytest.approx(7.0, abs=0.1)


def test_fit_with_too_few_games_uses_defaults() -> None:
    """Under the minimum, the documented defaults apply."""
    samples = _games(2023, 50, k=12.0, noise=1.0)
    params = fit_parameters(samples, target_season=2024, normalization=Z)
    assert params == default_parameters(Z)


def test_fit_ignores_target_and_later_seasons() -> None:
    """No lookahead: games from the season being predicted never enter a fit."""
    prior = _games(2023, 400, k=12.0, noise=7.0)
    baseline = fit_parameters(prior, target_season=2024, normalization=Z)
    leaky = prior + _games(2024, 400, k=40.0, noise=1.0)
    leaky += _games(2025, 400, k=-5.0, noise=1.0)
    assert fit_parameters(leaky, target_season=2024, normalization=Z) == baseline


def test_fit_with_only_current_season_uses_defaults() -> None:
    """If every game is from the target season there is no usable history."""
    samples = _games(2024, 400, k=12.0, noise=1.0)
    params = fit_parameters(samples, target_season=2024, normalization=Z)
    assert not params.fitted


def test_fit_non_positive_k_falls_back() -> None:
    """A composite that predicts the wrong way is not trusted."""
    samples = _games(2023, 400, k=-3.0, noise=1.0)
    params = fit_parameters(samples, target_season=2024, normalization=Z)
    assert not params.fitted


def test_fit_removes_hfa_only_for_home_sites() -> None:
    """Neutral-site games do not have HFA taken off their margin."""
    samples = [FitSample(2023, 1.0, 0.0, 10.0, neutral_site=True) for _ in range(300)]
    params = fit_parameters(samples, target_season=2024, normalization=Z, min_games=10)
    assert params.k == pytest.approx(10.0)


def test_predicted_margin_uses_hfa_only_at_home() -> None:
    """HFA is added at home venues and dropped at neutral ones."""
    assert predicted_margin(PARAMS, 1.0, 0.0, neutral_site=False) == 12.5
    assert predicted_margin(PARAMS, 1.0, 0.0, neutral_site=True) == 10.0
