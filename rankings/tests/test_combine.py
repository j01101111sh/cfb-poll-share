"""Tests for the pure combine step shared by consensus and multi-step rankings."""

import pytest

from rankings.models import CombineMethod, UnrankedRule
from rankings.services.combine import RankedSource, combine

AVERAGE = CombineMethod.AVERAGE_RANK
PLACEHOLDER = UnrankedRule.PLACEHOLDER
LISTED = UnrankedRule.LISTED_ONLY


def _order(
    sources: list[RankedSource], method: str, rule: str = PLACEHOLDER
) -> list[int]:
    """Return the merged item keys, best first."""
    return [item.key for item in combine(sources, method, rule)]


def test_average_rank_weights_sources() -> None:
    """Average rank is the weighted mean of ranks, lower is better."""
    first = RankedSource.of("one", 1.0, {1: 1, 2: 2, 3: 3})
    second = RankedSource.of("two", 1.0, {3: 1, 2: 2, 1: 3})
    even = combine([first, second], AVERAGE, PLACEHOLDER)
    assert [(i.key, i.rank, i.score) for i in even] == [
        (1, 1, 2.0),
        (3, 2, 2.0),
        (2, 3, 2.0),
    ]
    heavy = RankedSource.of("two", 3.0, {3: 1, 2: 2, 1: 3})
    assert _order([first, heavy], AVERAGE) == [3, 2, 1]
    assert combine([first, heavy], AVERAGE, PLACEHOLDER)[0].score == pytest.approx(
        (3 * 1 + 1 * 3) / 4
    )


def test_ties_break_by_listing_then_best_rank_then_name() -> None:
    """Equal scores fall back to more sources listing it, best rank, then name."""
    sources = [
        RankedSource.of("a", 1.0, {1: 1, 2: 2, 3: 3, 4: 4}),
        RankedSource.of("b", 1.0, {1: 4, 2: 3, 3: 2, 4: 1}),
    ]
    names = {1: "Zed", 2: "Yak", 3: "Xi", 4: "Ace"}
    got = combine(sources, AVERAGE, PLACEHOLDER, names=names)
    # All score 2.5 and are listed twice; best ranks are 1,1,2,2 so name decides inside.
    assert [i.key for i in got] == [4, 1, 3, 2]
    assert [i.rank for i in got] == [1, 2, 3, 4]


def test_placeholder_counts_unlisted_below_the_list() -> None:
    """A team a source omits is ranked just below that source's list."""
    poll = RankedSource.of("poll", 1.0, {1: 1, 2: 2})
    full = RankedSource.of("full", 1.0, {1: 3, 2: 2, 3: 1})
    got = {i.key: i for i in combine([poll, full], AVERAGE, PLACEHOLDER)}
    assert got[3].score == (3 + 1) / 2  # poll size 2, so the placeholder is 3
    assert got[3].listed == 1
    assert got[1].score == 2.0


def test_listed_only_ignores_sources_that_omit_the_team() -> None:
    """With listed_only a team is scored only over the sources that list it."""
    poll = RankedSource.of("poll", 1.0, {1: 1, 2: 2})
    full = RankedSource.of("full", 1.0, {1: 3, 2: 2, 3: 1})
    got = {i.key: i for i in combine([poll, full], AVERAGE, LISTED)}
    assert got[3].score == 1.0
    assert got[3].rank == 1
    placeholder = {i.key: i for i in combine([poll, full], AVERAGE, PLACEHOLDER)}
    assert placeholder[3].rank > got[3].rank


def test_borda_uses_the_25_place_ladder() -> None:
    """First is 25 points, 25th is 1, and lower or unlisted is 0; higher is better."""
    deep = RankedSource.of("deep", 1.0, {i: i for i in range(1, 31)})
    short = RankedSource.of("short", 1.0, {1: 1})
    got = {i.key: i for i in combine([deep, short], CombineMethod.BORDA, PLACEHOLDER)}
    assert got[1].score == (25 + 25) / 2
    assert got[2].score == (24 + 0) / 2
    assert got[26].score == 0
    assert got[30].score == 0
    assert combine([deep, short], CombineMethod.BORDA, PLACEHOLDER)[0].key == 1


def test_normalized_scales_by_list_length() -> None:
    """The last place of a long list is not worth as much as of a short one."""
    short = RankedSource.of("short", 1.0, {1: 1, 2: 2})
    long = RankedSource.of("long", 1.0, {i: i for i in range(1, 11)})
    got = {i.key: i for i in combine([short, long], CombineMethod.NORMALIZED, LISTED)}
    assert got[2].score == pytest.approx((0.5 + 0.9) / 2)
    assert got[10].score == pytest.approx(0.1)
    assert got[1].score == 1.0


def test_limit_and_items_only_in_one_source() -> None:
    """Items listed by any source are merged, and ``limit`` keeps the top."""
    one = RankedSource.of("one", 1.0, {1: 1})
    two = RankedSource.of("two", 1.0, {2: 1})
    assert len(combine([one, two], AVERAGE, PLACEHOLDER)) == 2
    assert len(combine([one, two], AVERAGE, PLACEHOLDER, limit=1)) == 1


@pytest.mark.parametrize(
    ("sources", "method", "rule"),
    [
        ([], AVERAGE, PLACEHOLDER),
        ([RankedSource.of("zero", 0.0, {1: 1})], AVERAGE, PLACEHOLDER),
        ([RankedSource.of("ok", 1.0, {1: 1})], "median", PLACEHOLDER),
        ([RankedSource.of("ok", 1.0, {1: 1})], AVERAGE, "guess"),
    ],
)
def test_bad_input_is_rejected(
    sources: list[RankedSource], method: str, rule: str
) -> None:
    """No sources, a non-positive weight, or an unknown method or rule raise."""
    with pytest.raises(ValueError, match=r"."):
        combine(sources, method, rule)
