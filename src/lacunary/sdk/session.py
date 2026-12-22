"""Sessions: a pinned scope, actor, run and snapshot, with the direct recording API and queries.

Decorators and direct calls build facts with the same methods, so both emit identical facts.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from lacunary.application import Receipt, build_report, render_markdown
from lacunary.domain import (
    UNBOUND,
    AssessmentRecord,
    AssessmentRecorded,
    CallEnded,
    CallStarted,
    CallStatus,
    Citation,
    DeliveryRecorded,
    Disposition,
    ErrorCode,
    Explanation,
    Fact,
    Manifest,
    ManifestPublished,
    NextAction,
    Provenance,
    Ranked,
    Rejected,
    RetrievalRecorded,
    Scope,
    Span,
    Summary,
)
from lacunary.engine import (
    ReviewState,
    explain,
    latest_delivery,
    next_action,
    rank,
    summarize,
)

if TYPE_CHECKING:
    from lacunary.sdk.review import Review

PRODUCER = "lacunary.sdk"


class Session:
    def __init__(self, review: Review, scope: Scope, actor: str, run_id: str) -> None:
        self._review = review
        self.scope = scope
        self.actor = actor
        self.run_id = run_id
        self.snapshot = review.ledger.state(scope).snapshot

    def publish(self, manifest: Manifest, snapshot: str) -> Receipt:
        """Activate a new snapshot. The session advances to it explicitly; nothing else does."""
        fact = ManifestPublished(
            event_id=self._id("event"), scope=self.scope, snapshot=snapshot, manifest=manifest
        )
        receipt = self.record(fact)
        self.snapshot = snapshot
        return receipt

    def record(self, *facts: Fact) -> Receipt:
        """Commit facts as one atomic command."""
        receipt = self._review.ledger.submit(
            self.scope,
            self._id("command"),
            facts,
            Provenance(actor=self.actor, run_id=self.run_id, producer=PRODUCER),
        )
        self._review._count(accepted=len(receipt.accepted), deduplicated=len(receipt.deduplicated))
        return receipt

    def record_retrieval(self, refs: Sequence[str] = (), spans: Sequence[Span] = ()) -> Receipt:
        return self.record(self.retrieval(refs, spans))

    def record_delivery(
        self,
        full: Sequence[str] = (),
        partial: Sequence[str] = (),
        boundary: str = "model",
        spans: Sequence[Span] = (),
    ) -> Receipt:
        return self.record(self.delivery(full, partial, boundary, spans))

    def record_assessment(
        self, question: str, cites: Sequence[str], disposition: str = "present"
    ) -> Receipt:
        return self.record(self.assessment(question, cites, disposition))

    def unresolved(self) -> tuple[CallStarted, ...]:
        """Calls whose intent was recorded but whose outcome never was."""
        return tuple(self._state().open_calls.values())

    def reconcile(
        self, call_id: str, status: CallStatus = CallStatus.UNKNOWN, error_class: str | None = None
    ) -> Receipt:
        """Close an unresolved intent after checking the host's own receipt. Never redispatches;
        without trusted evidence of the outcome, leave the status unknown."""
        return self.record(self.call_ended(call_id, status, error_class))

    # Fact builders. `record(*facts)` commits several of them atomically.

    def retrieval(self, refs: Sequence[str] = (), spans: Sequence[Span] = ()) -> RetrievalRecorded:
        return RetrievalRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            refs=tuple(refs),
            spans=tuple(spans),
        )

    def delivery(
        self,
        full: Sequence[str] = (),
        partial: Sequence[str] = (),
        boundary: str = "model",
        spans: Sequence[Span] = (),
    ) -> DeliveryRecorded:
        return DeliveryRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            boundary=boundary,
            full=tuple(full),
            partial=tuple(partial),
            spans=tuple(spans),
        )

    def assessment(
        self, question: str, cites: Sequence[str], disposition: str = "present"
    ) -> AssessmentRecorded:
        """An answer whose cited units are each linked to the latest delivery that carried them
        in full. A unit never delivered in full cannot be cited; the refusal is kept."""
        state = self._state()
        event_id = self._id("event")
        evidence = []
        for unit in cites:
            delivery = latest_delivery(state, unit)
            if delivery is None:
                rejected = Rejected(
                    ErrorCode.INVALID_EVIDENCE, event_id, f"{unit} was never fully delivered"
                )
                self._review.ledger.reject(self.scope, event_id, rejected)
                raise rejected
            evidence.append(Citation(unit, delivery))
        return AssessmentRecorded(
            event_id=event_id,
            scope=self.scope,
            snapshot=self._bound(),
            assessment_id=self._id("assessment"),
            question=question,
            disposition=Disposition(disposition),
            evidence=tuple(evidence),
        )

    def call_started(
        self, call_id: str, operation: str, target: str, parent: str | None = None
    ) -> CallStarted:
        return CallStarted(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            call_id=call_id,
            operation=operation,
            target=target,
            parent=parent,
        )

    def call_ended(
        self, call_id: str, status: CallStatus, error_class: str | None = None
    ) -> CallEnded:
        return CallEnded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            call_id=call_id,
            status=status,
            error_class=error_class,
        )

    def coverage(self) -> Summary:
        return summarize(self._state())

    def gaps(self, limit: int = 20) -> Ranked:
        ranked = rank(self._state())
        return Ranked(actionable=ranked.actionable[:limit], blocked=ranked.blocked)

    def next_action(self) -> NextAction:
        return next_action(self._state())

    def explain(self, question: str) -> Explanation:
        return explain(self._state(), question)

    def history(self, question: str) -> tuple[AssessmentRecord, ...]:
        return explain(self._state(), question).history

    def report(self) -> dict[str, Any]:
        ledger = self._review.ledger
        return build_report(self._state(), ledger.verify(self.scope))

    def report_markdown(self) -> str:
        return render_markdown(self.report())

    def _state(self) -> ReviewState:
        return self._review.ledger.state(self.scope)

    def _bound(self) -> str:
        return self.snapshot or UNBOUND

    def _id(self, kind: str) -> str:
        return self._review.ids(kind)


class AsyncSession:
    """The same session for async hosts. Local commits are short and synchronous; no hidden loop
    or thread is created."""

    def __init__(self, session: Session) -> None:
        self.sync = session
        self.scope = session.scope
        self.run_id = session.run_id

    @property
    def snapshot(self) -> str | None:
        return self.sync.snapshot

    async def publish(self, manifest: Manifest, snapshot: str) -> Receipt:
        return self.sync.publish(manifest, snapshot)

    async def record(self, *facts: Fact) -> Receipt:
        return self.sync.record(*facts)

    async def record_retrieval(
        self, refs: Sequence[str] = (), spans: Sequence[Span] = ()
    ) -> Receipt:
        return self.sync.record_retrieval(refs, spans)

    async def record_delivery(
        self,
        full: Sequence[str] = (),
        partial: Sequence[str] = (),
        boundary: str = "model",
        spans: Sequence[Span] = (),
    ) -> Receipt:
        return self.sync.record_delivery(full, partial, boundary, spans)

    async def record_assessment(
        self, question: str, cites: Sequence[str], disposition: str = "present"
    ) -> Receipt:
        return self.sync.record_assessment(question, cites, disposition)

    async def unresolved(self) -> tuple[CallStarted, ...]:
        return self.sync.unresolved()

    async def reconcile(
        self, call_id: str, status: CallStatus = CallStatus.UNKNOWN, error_class: str | None = None
    ) -> Receipt:
        return self.sync.reconcile(call_id, status, error_class)

    async def coverage(self) -> Summary:
        return self.sync.coverage()

    async def gaps(self, limit: int = 20) -> Ranked:
        return self.sync.gaps(limit)

    async def next_action(self) -> NextAction:
        return self.sync.next_action()

    async def explain(self, question: str) -> Explanation:
        return self.sync.explain(question)

    async def history(self, question: str) -> tuple[AssessmentRecord, ...]:
        return self.sync.history(question)

    async def report(self) -> dict[str, Any]:
        return self.sync.report()

    async def report_markdown(self) -> str:
        return self.sync.report_markdown()


class SessionContext:
    """`with review.session(...) as run` or `async with review.session(...) as run`."""

    def __init__(self, review: Review, factory: Callable[[], Session]) -> None:
        self._review = review
        self._factory = factory
        self._tokens: list[Any] = []

    def __enter__(self) -> Session:
        session = self._factory()
        self._tokens.append(self._review._current.set(session))
        return session

    def __exit__(self, *exc: object) -> None:
        self._review._current.reset(self._tokens.pop())

    async def __aenter__(self) -> AsyncSession:
        return AsyncSession(self.__enter__())

    async def __aexit__(self, *exc: object) -> None:
        self.__exit__(*exc)
