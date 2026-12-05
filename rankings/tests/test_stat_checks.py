"""Tests for duplicate, overlapping and thin-coverage stat checks."""

import logging
from collections.abc import Sequence

import pytest

from rankings.services.scoring import (
    InvalidScoringInputError,
    ScoringComponent,
    ScoringOptions,
    normalize_weights,
    score_teams,
)
from rankings.services.stat_checks import (
    StatInfo,
    StatWarningCode,
    check_stats,
    pearson,
    warnings_by_stat,
)

type Matrix = dict[int, dict[str, float | None]]


def _matrix(**columns: Sequence[float | None]) -> Matrix:
    """Build a matrix from per-stat columns, one team per position."""
    size = len(next(iter(columns.values())))
    return {
        team: {key: col[team] for key, col in columns.items()} for team in range(size)
    }


BASE = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
NOISE = [5.0, 1.0, 9.0, 3.0, 8.0, 2.0, 10.0, 4.0, 7.0, 6.0]


def test_duplicate_stat_is_blocked_with_friendly_message() -> None:
    """The same stat twice raises, and the message says what to do."""
    with pytest.raises(InvalidScoringInputError, match=r"twice\. Remove one"):
        normalize_weights([ScoringComponent("a", 1), ScoringComponent("a", 2)])


def test_total_weight_zero_is_blocked() -> None:
    """Weights adding up to 0 raise a message about the total."""
    with pytest.raises(InvalidScoringInputError, match="add up to 0"):
        normalize_weights([ScoringComponent("a", 0), ScoringComponent("b", 0)])


def test_pearson_perfect_and_no_spread() -> None:
    """R is 1 for a line, -1 for a falling line and None without spread."""
    assert pearson(BASE, [2 * x for x in BASE]) == pytest.approx(1.0)
    assert pearson(BASE, [-x for x in BASE]) == pytest.approx(-1.0)
    assert pearson(BASE, [3.0] * len(BASE)) is None


def test_same_family_warns_naming_both_stats() -> None:
    """Two stats in one family raise a same_family warning."""
    matrix = _matrix(a=NOISE, b=BASE)
    stats = [
        StatInfo("a", label="Points per game", family="off_points"),
        StatInfo("b", label="Scoring offense", family="off_points"),
    ]
    (warning,) = check_stats(matrix, stats)
    assert warning.code == StatWarningCode.SAME_FAMILY
    assert warning.stat_keys == ("a", "b")
    assert "Points per game" in warning.message
    assert "Scoring offense" in warning.message


def test_different_families_do_not_warn() -> None:
    """Uncorrelated stats in different families raise nothing."""
    matrix = _matrix(a=NOISE, b=BASE)
    stats = [StatInfo("a", family="x"), StatInfo("b", family="y")]
    assert check_stats(matrix, stats) == ()


def test_high_correlation_warns_with_r() -> None:
    """|r| >= 0.9 names the pair and r."""
    matrix = _matrix(a=BASE, b=[x * 2 + 0.1 * (x % 3) for x in BASE])
    (warning,) = check_stats(matrix, [StatInfo("a"), StatInfo("b")])
    assert warning.code == StatWarningCode.CORRELATED
    assert warning.correlation is not None
    assert warning.correlation > 0.9
    assert f"{warning.correlation:.2f}" in warning.message


def test_correlation_threshold_is_configurable() -> None:
    """A stricter or looser threshold changes whether the pair warns."""
    matrix = _matrix(a=BASE, b=[x + n for x, n in zip(BASE, NOISE, strict=True)])
    stats = [StatInfo("a"), StatInfo("b")]
    r = pearson(BASE, [x + n for x, n in zip(BASE, NOISE, strict=True)])
    assert r is not None
    assert check_stats(matrix, stats, correlation_threshold=0.99) == ()
    assert check_stats(matrix, stats, correlation_threshold=r - 0.01)


def test_polarity_is_applied_before_correlation() -> None:
    """A lower-is-better stat that falls as another rises counts the same thing twice."""
    matrix = _matrix(a=BASE, b=[-x for x in BASE])
    stats = [StatInfo("a"), StatInfo("b", higher_is_better=False)]
    (warning,) = check_stats(matrix, stats)
    assert warning.code == StatWarningCode.CORRELATED


def test_stat_against_its_own_inverse_warns_cancel() -> None:
    """Two same-polarity stats that mirror each other cancel."""
    matrix = _matrix(a=BASE, b=[-x for x in BASE])
    (warning,) = check_stats(matrix, [StatInfo("a"), StatInfo("b")])
    assert warning.code == StatWarningCode.CANCEL
    assert warning.correlation == pytest.approx(-1.0)


def test_same_family_opposite_polarity_warns_cancel_once() -> None:
    """A family shared by opposite-polarity stats is a cancel, not also a family warning."""
    matrix = _matrix(a=NOISE, b=BASE)
    stats = [
        StatInfo("a", family="f"),
        StatInfo("b", higher_is_better=False, family="f"),
    ]
    (warning,) = check_stats(matrix, stats)
    assert warning.code == StatWarningCode.CANCEL


def test_low_coverage_warns() -> None:
    """A stat covering under 80% of the cohort warns; exactly 80% does not."""
    seven = [*NOISE[:7], None, None, None]
    eight = [*NOISE[:8], None, None]
    (warning,) = check_stats(_matrix(a=seven), [StatInfo("a", label="Sacks")])
    assert warning.code == StatWarningCode.LOW_COVERAGE
    assert "70%" in warning.message
    assert check_stats(_matrix(a=eight), [StatInfo("a")]) == ()


def test_correlation_needs_enough_overlap() -> None:
    """Too few teams with both values skips the correlation check."""
    matrix = {0: {"a": 1.0, "b": 1.0}, 1: {"a": 2.0, "b": 2.0}, 2: {"a": 3.0, "b": 3.0}}
    assert check_stats(matrix, [StatInfo("a"), StatInfo("b")]) == ()


def test_warnings_group_by_stat() -> None:
    """Each warning appears under every stat it names."""
    matrix = _matrix(a=BASE, b=BASE, c=NOISE)
    warnings = check_stats(matrix, [StatInfo("a"), StatInfo("b"), StatInfo("c")])
    grouped = warnings_by_stat(warnings)
    assert set(grouped) == {"a", "b"}
    assert grouped["a"] == grouped["b"]


def test_score_teams_returns_and_logs_warnings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The engine returns structured and text warnings, and still scores."""
    matrix = _matrix(a=BASE, b=BASE)
    with caplog.at_level(logging.INFO, logger="rankings.services.stat_checks"):
        result = score_teams(
            matrix,
            [ScoringComponent("a", 1), ScoringComponent("b", 1)],
            stat_info={
                "a": StatInfo("a", label="A", family="f"),
                "b": StatInfo("b", label="B", family="f"),
            },
        )
    assert [w.code for w in result.stat_warnings] == [StatWarningCode.SAME_FAMILY]
    assert result.stat_warnings[0].message in result.warnings
    assert len(result.scores) == len(BASE)
    assert "same_family" in caplog.text


def test_score_teams_without_info_still_checks_correlation() -> None:
    """Families are optional; correlation and coverage still run."""
    result = score_teams(
        _matrix(a=BASE, b=BASE),
        [ScoringComponent("a", 1), ScoringComponent("b", 1)],
    )
    assert [w.code for w in result.stat_warnings] == [StatWarningCode.CORRELATED]


def test_score_teams_rejects_bad_check_options() -> None:
    """Thresholds outside their range are rejected."""
    comps = [ScoringComponent("a", 1)]
    with pytest.raises(InvalidScoringInputError):
        score_teams(_matrix(a=BASE), comps, ScoringOptions(correlation_threshold=0.0))
    with pytest.raises(InvalidScoringInputError):
        score_teams(_matrix(a=BASE), comps, ScoringOptions(min_coverage=1.5))
