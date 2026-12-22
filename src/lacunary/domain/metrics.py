"""Exact coverage arithmetic (MET-01, MET-03). Ratios are integer pairs; percentages are rendered,
never stored."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

MAX_SAFE_INTEGER = 2**53 - 1


@dataclass(frozen=True, slots=True)
class Ratio:
    numerator: int
    denominator: int

    def __post_init__(self) -> None:
        if not 0 <= self.numerator <= self.denominator:
            raise ValueError(f"invalid ratio {self.numerator}/{self.denominator}")
        if self.denominator > MAX_SAFE_INTEGER:
            raise OverflowError(f"denominator {self.denominator} exceeds the safe integer range")

    def percent(self) -> Decimal | None:
        """Percentage to one decimal, rounded half up from the exact value. None when the
        denominator is zero: an empty or all-zero population has no coverage to report."""
        if self.denominator == 0:
            return None
        tenths, remainder = divmod(self.numerator * 1000, self.denominator)
        if 2 * remainder >= self.denominator:
            tenths += 1
        return Decimal(tenths).scaleb(-1)

    def as_pair(self) -> list[int]:
        return [self.numerator, self.denominator]


@dataclass(frozen=True, slots=True)
class Coverage:
    """One predicate measured against one population, by count and by risk weight."""

    count: Ratio
    weight: Ratio

    @classmethod
    def of(cls, weights: dict[str, int], members: set[str]) -> Coverage:
        eligible = members.intersection(weights)
        return cls(
            count=Ratio(len(eligible), len(weights)),
            weight=Ratio(sum(weights[k] for k in eligible), sum(weights.values())),
        )
