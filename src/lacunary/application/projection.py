"""The persisted current-state projection: exact pairs, answers, statuses and gap order."""

from __future__ import annotations

from typing import Any

from lacunary.domain import Coverage
from lacunary.engine import ReviewState, rank, summarize


def projection(state: ReviewState) -> dict[str, Any]:
    summary = summarize(state)
    ranked = rank(state)
    return {
        "seq": summary.seq,
        "snapshot": summary.snapshot,
        "retrieved": _coverage(summary.retrieved),
        "delivered": _coverage(summary.delivered),
        "analyzed": _coverage(summary.analyzed),
        "questions": _coverage(summary.questions),
        "current": summary.current,
        "stale": list(summary.stale),
        "statuses": {key: str(s) for key, s in summary.statuses.items()},
        "actionable": [g.id for g in ranked.actionable],
        "blocked": {g.id: list(g.blockers) for g in ranked.blocked},
        "next": ranked.actionable[0].id if ranked.actionable else None,
    }


def _coverage(coverage: Coverage) -> dict[str, list[int]]:
    return {"count": coverage.count.as_pair(), "weight": coverage.weight.as_pair()}


def position(state: ReviewState) -> dict[str, Any]:
    """What a commit stores about the projection: the position it reflects and the snapshot in
    force. The projection itself is the engine state, kept in memory and in checkpoints, and is
    derived on read; recomputing and storing the full ranking on every write cost time in
    proportion to the whole review."""
    return {"seq": state.head, "snapshot": state.snapshot}
