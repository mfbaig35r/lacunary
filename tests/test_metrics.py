"""Exact ratios and rendering (MET-03, test T08)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from lacunary.domain import Coverage, Ratio
from lacunary.domain.metrics import MAX_SAFE_INTEGER


def test_t08_count_and_weight_coverage() -> None:
    coverage = Coverage.of({"U1": 2, "U2": 3, "U3": 5}, {"U1", "U2"})
    assert coverage.count == Ratio(2, 3)
    assert coverage.weight == Ratio(5, 10)
    assert coverage.count.percent() == Decimal("66.7")
    assert coverage.weight.percent() == Decimal("50.0")


def test_t08_empty_or_zero_weight_population_is_unavailable() -> None:
    assert Coverage.of({}, set()).weight.percent() is None
    zero = Coverage.of({"U1": 0, "U2": 0}, {"U1"})
    assert zero.weight.percent() is None
    assert zero.count.percent() == Decimal("50.0")


@pytest.mark.parametrize(
    ("numerator", "denominator", "shown"),
    [
        (1, 3, "33.3"),
        (1, 16, "6.3"),  # 6.25 rounds half up
        (1, 2000, "0.1"),  # 0.05 rounds half up
        (1, 2001, "0.0"),
        (0, 7, "0.0"),
        (7, 7, "100.0"),
    ],
)
def test_percent_rounds_half_up_from_the_exact_value(
    numerator: int, denominator: int, shown: str
) -> None:
    assert Ratio(numerator, denominator).percent() == Decimal(shown)


def test_rejects_impossible_and_oversized_ratios() -> None:
    with pytest.raises(ValueError):
        Ratio(4, 3)
    with pytest.raises(ValueError):
        Ratio(-1, 3)
    with pytest.raises(OverflowError):
        Ratio(0, MAX_SAFE_INTEGER + 1)
