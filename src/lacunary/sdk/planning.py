"""A manual planning loop (PLN-01). Lacunary recommends; the host decides and executes.

    for gap in run.plan(max_steps=30):
        handle(gap)          # deliver the missing units, assess, or repair a source

The loop yields the next actionable gap until there is none, the same gap comes back with nothing
recorded in between, the step limit is reached, or the host breaks out. Whatever ends it, one
`plan.recorded` fact keeps the starting position, policy, gaps visited and the reason.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from lacunary.domain import Gap, PlanRecorded

if TYPE_CHECKING:
    from lacunary.sdk.session import Session


class ManualLoop:
    def __init__(self, session: Session, max_steps: int) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        self._session = session
        self._max_steps = max_steps
        self.visited: list[str] = []
        self.stop_reason: str | None = None
        self.record: PlanRecorded | None = None

    def __iter__(self) -> Iterator[Gap]:
        ledger = self._session._review.ledger
        started = ledger.state(self._session.scope).head
        reason = "HOST_STOPPED"
        previous: tuple[str, int] | None = None
        try:
            for _ in range(self._max_steps):
                action = self._session.next_action()
                if action.gap is None:
                    reason = action.stop_reason or "NO_OPEN_QUESTIONS"
                    return
                head = ledger.state(self._session.scope).head
                if previous == (action.gap.id, head):
                    reason = f"NO_PROGRESS on {action.gap.id}"
                    return
                previous = (action.gap.id, head)
                self.visited.append(action.gap.id)
                yield action.gap
            reason = "MAX_STEPS"
        finally:
            self.stop_reason = reason
            self.record = self._session.plan_recorded(started, self.visited, reason)
            self._session.record(self.record)
