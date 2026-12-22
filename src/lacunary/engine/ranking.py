"""Recommendation scores, kept apart from raw risk weights (GAP-05).

The default order needs no ranker: risk weight, then missing units, then gap ID. A ranker adds a
score that may weigh cost, novelty and uncertainty, and shows every contribution. Rankers read
gaps; they never write weights, so feedback can change a ranker's revision but never history.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from lacunary.domain import Gap, Score, Status
from lacunary.engine.state import ReviewState

TIE_BREAK = "gap ID, UTF-8 bytes"


class Ranker(Protocol):
    @property
    def version(self) -> str: ...

    def score(self, gap: Gap, state: ReviewState) -> Score: ...


@dataclass(frozen=True, slots=True)
class WeightedRanker:
    """A linear score. Each term lies in [0, 1] before its coefficient, so a coefficient reads
    as the most that term can add (or, for cost, subtract)."""

    risk: float = 1.0
    cost: float = 0.0
    novelty: float = 0.0
    uncertainty: float = 0.0
    version: str = "weighted/1"

    def score(self, gap: Gap, state: ReviewState) -> Score:
        heaviest = max((q.weight for q in state.questions.values()), default=0) or 1
        work = gap.estimated_work if gap.estimated_work is not None else 2
        contributions = {
            "risk": self.risk * gap.weight / heaviest,
            "cost": -self.cost * min(work, 2) / 2,
            "novelty": self.novelty * (1.0 if gap.status is Status.UNTOUCHED else 0.0),
            "uncertainty": self.uncertainty
            * (1.0 if gap.status in (Status.STALE, Status.CONFLICT) else 0.0),
        }
        return Score(
            value=round(sum(contributions.values()), 9),
            contributions={k: round(v, 9) for k, v in contributions.items()},
            ranker=self.version,
            scale="sum of weighted terms, each term in [0, 1]; higher ranks first",
            tie_break=TIE_BREAK,
        )
