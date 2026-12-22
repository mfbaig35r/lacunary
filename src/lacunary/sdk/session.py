"""Sessions: a pinned scope, actor, run and snapshot, with the direct recording API and queries.

Decorators and direct calls build facts with the same methods, so both emit identical facts.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lacunary.application import (
    DEFAULT_PAGE,
    Action,
    CollectionProvider,
    Forbidden,
    Page,
    Receipt,
    StagingError,
    build_report,
    export_package,
    page_gaps,
    render_markdown,
    stage,
)
from lacunary.domain import (
    UNBOUND,
    Absence,
    AdjudicationRecorded,
    AssessmentRecord,
    AssessmentRecorded,
    CallEnded,
    CallStarted,
    CallStatus,
    CaptureDegraded,
    CaptureReconciled,
    Citation,
    DeliveryRecorded,
    Disposition,
    ErrorCode,
    Explanation,
    Fact,
    Gap,
    GapQuery,
    ImpactReviewed,
    InventoryRefreshFailed,
    Manifest,
    ManifestDelta,
    ManifestPublished,
    ManifestRevised,
    NextAction,
    PlanRecorded,
    Provenance,
    Ranked,
    Rejected,
    RetrievalRecorded,
    RunEnded,
    RunStarted,
    RunView,
    Scope,
    SelectionRecorded,
    Span,
    Summary,
)
from lacunary.domain.codec import canonical
from lacunary.engine import (
    Ranker,
    ReviewState,
    explain,
    latest_delivery,
    next_action,
    rank,
    restrict,
    run_view,
    summarize,
)
from lacunary.sdk.planning import ManualLoop
from lacunary.sdk.telemetry import current_trace
from lacunary.sdk.types import Assessment, CaptureError
from lacunary.versions import versions

if TYPE_CHECKING:
    from lacunary.sdk.review import Review

PRODUCER = "lacunary.sdk"


class Session:
    def __init__(
        self,
        review: Review,
        scope: Scope,
        actor: str,
        run_id: str,
        role: str = "agent",
        principal: str | None = None,
        owns_run: bool = True,
    ) -> None:
        self._review = review
        self.scope = scope
        self.actor = actor
        self.run_id = run_id
        self.role = role
        self.principal = principal or review.ledger.owner
        self._owns_run = owns_run
        self._run_started = False
        self._intents: set[str] = set()
        self._remote: tuple[str | None, str | None] = (None, None)
        self._authorize(Action.READ)
        self.snapshot = review.ledger.state(scope).snapshot

    def publish(self, manifest: Manifest, snapshot: str) -> Receipt:
        """Activate a new snapshot. The session advances to it explicitly; nothing else does."""
        self._authorize(Action.ADMINISTER)
        fact = ManifestPublished(
            event_id=self._id("event"), scope=self.scope, snapshot=snapshot, manifest=manifest
        )
        receipt = self.record(fact)
        self.snapshot = snapshot
        return receipt

    def record(self, *facts: Fact) -> Receipt:
        """Commit facts as one atomic command. Configured assessment validators run first; a
        refusal is kept with its reasons and nothing is committed."""
        self._authorize(Action.RECORD)
        for fact in facts:
            if isinstance(fact, AssessmentRecorded) and self._review.validators:
                state = self._state()
                problems = [p for v in self._review.validators for p in v.validate(state, fact)]
                if problems:
                    rejected = Rejected(
                        ErrorCode.INVALID_EVIDENCE, fact.event_id, "; ".join(problems)
                    )
                    self._review.ledger.reject(self.scope, fact.event_id, rejected)
                    raise rejected
        opening = self._opening()
        trace_id, span_id = current_trace()
        receipt = self._review.ledger.submit(
            self.scope,
            self._id("command"),
            (*opening, *facts),
            Provenance(
                actor=self.actor,
                run_id=self.run_id,
                producer=PRODUCER,
                role=self.role,
                trace_id=trace_id,
                span_id=span_id,
            ),
        )
        self._run_started = self._run_started or bool(opening)
        self._review._count(accepted=len(receipt.accepted), deduplicated=len(receipt.deduplicated))
        return receipt

    def token(self, ttl: timedelta = timedelta(minutes=5)) -> str:
        """A signed, expiring token that lets another task, thread or process continue this
        session with `Review.attach`, keeping parent and root links (DEC-01)."""
        return self._review._issue(self, ttl)

    def _opening(self) -> tuple[Fact, ...]:
        """The run's start marker, written with the run's first command. A run some other
        session already opened is left to that session to close."""
        if not self._owns_run or self._run_started:
            return ()
        if self.run_id in self._review.ledger.state(self.scope).open_runs:
            self._owns_run = False
            return ()
        return (
            RunStarted(
                event_id=self._id("marker"),
                scope=self.scope,
                snapshot=self._bound(),
                run_id=self.run_id,
                actor=self.actor,
                role=self.role,
                config_digest=self._review.config_digest,
                versions_digest=hashlib.sha256(canonical(versions())).hexdigest(),
            ),
        )

    def _close(self, failed: bool) -> None:
        """Release the session: say what is still pending and write the run's end marker."""
        if self._intents:
            self._review._count(pending_at_exit=len(self._intents))
            self._review._signal(
                "PENDING_AT_EXIT",
                f"{len(self._intents)} controlled calls have no recorded outcome",
            )
        if not self._run_started:
            return
        try:
            self.record(
                RunEnded(
                    event_id=self._id("marker"),
                    scope=self.scope,
                    snapshot=self._bound(),
                    run_id=self.run_id,
                    status="error" if failed else "complete",
                    pending=len(self._intents),
                )
            )
        except Exception as exc:
            self._review._problem(exc)

    def record_retrieval(self, refs: Sequence[str] = (), spans: Sequence[Span] = ()) -> Receipt:
        return self.record(self.retrieval(refs, spans))

    def record_delivery(
        self,
        full: Sequence[str] = (),
        partial: Sequence[str] = (),
        boundary: str = "model",
        spans: Sequence[Span] = (),
        verified: bool = True,
    ) -> Receipt:
        return self.record(self.delivery(full, partial, boundary, spans, verified))

    def record_assessment(
        self, question: str, cites: Sequence[str], disposition: str = "present"
    ) -> Receipt:
        return self.record(self.assessment(question, cites, disposition))

    def refresh(self, provider: CollectionProvider, snapshot: str, page_size: int = 500) -> Receipt:
        """Enumerate the provider in pages, check the whole set, then publish it atomically. If
        anything fails, the previous snapshot stays active with a freshness warning, and the
        StagingError is raised to the host."""
        self._authorize(Action.ADMINISTER)
        try:
            manifest = stage(provider, page_size)
        except StagingError as failure:
            watermark = provider.describe().watermark
            self.record(
                InventoryRefreshFailed(
                    event_id=self._id("event"),
                    scope=self.scope,
                    snapshot=self._bound(),
                    watermark=watermark,
                    reason="; ".join(failure.problems)[:2000],
                )
            )
            raise
        return self.publish(manifest, snapshot)

    def revise(self, delta: ManifestDelta, snapshot: str) -> Receipt:
        """Activate a new snapshot as changes to the current one; unchanged members are not
        restated."""
        self._authorize(Action.ADMINISTER)
        assert self.snapshot is not None, "revise needs an active snapshot; publish first"
        fact = ManifestRevised(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=snapshot,
            base=self.snapshot,
            delta=delta,
        )
        receipt = self.record(fact)
        self.snapshot = snapshot
        return receipt

    def adjudicate(self, question: str, chosen: str, rationale: str) -> Receipt:
        """Resolve competing answers by choosing one, with the reviewer's rationale."""
        self._authorize(Action.ADMINISTER)
        return self.record(self.adjudication(question, chosen, rationale))

    def record_selection(
        self, refs: Sequence[str] = (), spans: Sequence[Span] = (), stage: str = "selection"
    ) -> Receipt:
        return self.record(self.selection(refs, spans, stage=stage))

    def reconcile_capture(self, degraded: str, outcome: str, proof: str) -> Receipt:
        """Close a capture degradation: `recovered` once the missing facts have been recorded,
        `lost` when they cannot be. `proof` names what the host relied on."""
        return self.record(self.capture_reconciled(degraded, outcome, proof))

    def open_degradations(self) -> tuple[CaptureDegraded, ...]:
        return tuple(self._state().degraded.values())

    def plan(self, max_steps: int = 30) -> ManualLoop:
        """A manual planning loop over `next_action`; see `lacunary.sdk.planning`."""
        return ManualLoop(self, max_steps)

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

    def retrieval(
        self, refs: Sequence[str] = (), spans: Sequence[Span] = (), cache: str | None = None
    ) -> RetrievalRecorded:
        return RetrievalRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            refs=tuple(refs),
            spans=tuple(spans),
            cache=cache,
        )

    def selection(
        self,
        refs: Sequence[str] = (),
        spans: Sequence[Span] = (),
        stage: str = "selection",
        cache: str | None = None,
    ) -> SelectionRecorded:
        return SelectionRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            refs=tuple(refs),
            spans=tuple(spans),
            stage=stage,
            cache=cache,
        )

    def delivery(
        self,
        full: Sequence[str] = (),
        partial: Sequence[str] = (),
        boundary: str = "model",
        spans: Sequence[Span] = (),
        verified: bool = True,
    ) -> DeliveryRecorded:
        return DeliveryRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            boundary=boundary,
            full=tuple(full),
            partial=tuple(partial),
            spans=tuple(spans),
            verified=verified,
        )

    def answer(
        self, answer: Assessment, model: str | None = None, prompt: str | None = None
    ) -> AssessmentRecorded:
        """An assessment from an extractor's structured result. Actor and role come from this
        session, never from the result."""
        return self.assessment(
            answer.question,
            answer.cites,
            answer.disposition,
            upstream=answer.upstream,
            evidence_policy=answer.evidence_policy,
            conclusion=answer.conclusion,
            adverse=answer.adverse,
            model=model,
            prompt=prompt,
            supersedes=answer.supersedes,
            absence=answer.absence,
            cache=answer.cache,
        )

    def assessment(
        self,
        question: str,
        cites: Sequence[str],
        disposition: str = "present",
        *,
        upstream: Sequence[str] = (),
        evidence_policy: str | None = None,
        conclusion: str | None = None,
        adverse: bool = False,
        model: str | None = None,
        prompt: str | None = None,
        supersedes: str | None = None,
        absence: Absence | None = None,
        cache: str | None = None,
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
            upstream=tuple(upstream),
            actor=self.actor,
            role=self.role,
            evidence_policy=evidence_policy,
            conclusion=conclusion,
            adverse=adverse,
            model=model,
            prompt=prompt,
            run_id=self.run_id,
            supersedes=supersedes,
            absence=absence,
            cache=cache,
        )

    def review_impact(
        self, cause: str, keep: Sequence[str], reopen: Sequence[str], rationale: str
    ) -> Receipt:
        """Decide on the answers held because the reach of `cause` exceeded the impact bound:
        list every held question once, in `keep` (its answer counts again) or `reopen`."""
        self._authorize(Action.ADMINISTER)
        return self.record(
            ImpactReviewed(
                event_id=self._id("event"),
                scope=self.scope,
                snapshot=self._bound(),
                cause=cause,
                keep=tuple(keep),
                reopen=tuple(reopen),
                rationale=rationale,
                actor=self.actor,
            )
        )

    def adjudication(self, question: str, chosen: str, rationale: str) -> AdjudicationRecorded:
        return AdjudicationRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            question=question,
            chosen=chosen,
            rationale=rationale,
            actor=self.actor,
        )

    def call_started(
        self,
        call_id: str,
        operation: str,
        target: str,
        parent: str | None = None,
        *,
        logical: str | None = None,
        root: str | None = None,
        attempt: int = 1,
        parameters: str | None = None,
        model: str | None = None,
    ) -> CallStarted:
        return CallStarted(
            event_id=self._id("marker"),
            scope=self.scope,
            snapshot=self._bound(),
            call_id=call_id,
            operation=operation,
            target=target,
            parent=parent,
            logical=logical,
            root=root,
            attempt=attempt,
            parameters=parameters,
            model=model,
        )

    def call_ended(
        self,
        call_id: str,
        status: CallStatus,
        error_class: str | None = None,
        *,
        returned: int | None = None,
        truncated: bool = False,
    ) -> CallEnded:
        return CallEnded(
            event_id=self._id("marker"),
            scope=self.scope,
            snapshot=self._bound(),
            call_id=call_id,
            status=status,
            error_class=error_class,
            returned=returned,
            truncated=truncated,
        )

    def plan_recorded(
        self, started_seq: int, gaps: Sequence[str], stop_reason: str
    ) -> PlanRecorded:
        return PlanRecorded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            started_seq=started_seq,
            policy=self._review.ledger.policy.revision,
            gaps=tuple(gaps),
            steps=len(gaps),
            stop_reason=stop_reason,
        )

    def capture_degraded(self, reason: str, missing: Sequence[str] = ()) -> CaptureDegraded:
        return CaptureDegraded(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            reason=reason,
            missing=tuple(missing),
        )

    def capture_reconciled(self, degraded: str, outcome: str, proof: str) -> CaptureReconciled:
        return CaptureReconciled(
            event_id=self._id("event"),
            scope=self.scope,
            snapshot=self._bound(),
            degraded=degraded,
            outcome=outcome,
            proof=proof,
        )

    def coverage(self, as_of: int | None = None) -> Summary:
        return summarize(self._state(as_of))

    def gaps(self, limit: int = 20) -> Ranked:
        return rank(self._state(), limit=limit)

    def gap_page(
        self,
        query: GapQuery | None = None,
        cursor: str | None = None,
        limit: int = DEFAULT_PAGE,
        ranker: Ranker | None = None,
    ) -> Page:
        """A filtered page of gaps. Pass `next_cursor` back for the following page; a cursor from
        another query, view, policy, snapshot or position is refused."""
        ledger = self._review.ledger
        hidden = self._hidden()
        view = hashlib.sha256(canonical([self.principal, sorted(hidden)])).hexdigest()[:16]
        return page_gaps(
            self._state(),
            query or GapQuery(),
            view=view,
            policy=ledger.policy.revision,
            secret=ledger.secret("cursor"),
            cursor=cursor,
            limit=limit,
            ranker=ranker,
        )

    def export_package(self, directory: str | Path) -> Path:
        """Write a self-contained, verifiable package of this scope's ledger to an explicit,
        empty directory."""
        self._authorize(Action.EXPORT)
        return export_package(
            self._review.ledger.store,
            self.scope,
            Path(directory),
            {
                "exported_by": self.actor,
                "exported_at": self._review.ledger.now(),
                "versions": versions(),
            },
        )

    def run_coverage(self) -> RunView:
        """What this run answered, apart from answers inherited from earlier runs (MET-05)."""
        return run_view(self._state(), self.run_id)

    def next_action(self) -> NextAction:
        self._authorize(Action.ISSUE_WORK)
        return next_action(self._state())

    def execute(self, gap: Gap) -> str:
        """Hand a gap to the configured executor, if there is one (EXT-02). Without an executor
        this refuses: the host carries out recommendations itself."""
        self._authorize(Action.ISSUE_WORK)
        if self._review.executor is None:
            raise CaptureError("NO_EXECUTOR", "no executor is configured; act on the gap yourself")
        return self._review.executor.execute(gap, self._review.ledger.state(self.scope).head)

    def explain(self, question: str) -> Explanation:
        return explain(self._state(), question)

    def history(self, question: str) -> tuple[AssessmentRecord, ...]:
        return explain(self._state(), question).history

    def report(self, as_of: int | None = None, actor: str | None = None) -> dict[str, Any]:
        """The coverage report. `actor` narrows the answer listings; coverage counts everyone."""
        ledger = self._review.ledger
        report = build_report(
            self._state(as_of),
            ledger.verify(self.scope),
            policy=ledger.policy,
            generated_at=ledger.now(),
            as_of=as_of,
            actor=actor,
            own_run=self.run_id,
        )
        report["versions"] = versions()
        return report

    def report_markdown(self, as_of: int | None = None, actor: str | None = None) -> str:
        return render_markdown(self.report(as_of, actor))

    def _state(self, as_of: int | None = None) -> ReviewState:
        """The ledger's state as this principal may see it, now or as of a position. Permissions
        are checked again on every read."""
        self._authorize(Action.READ)
        return restrict(self._review.ledger.state(self.scope, as_of=as_of), self._hidden())

    def _hidden(self) -> frozenset[str]:
        return self._review.authorizer.hidden_documents(self.principal, self.scope)

    def _authorize(self, action: Action) -> None:
        if not self._review.authorizer.allows(self.principal, action, self.scope):
            raise Forbidden(self.principal, action, self.scope)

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

    def token(self, ttl: timedelta = timedelta(minutes=5)) -> str:
        return self.sync.token(ttl)

    async def revise(self, delta: ManifestDelta, snapshot: str) -> Receipt:
        return self.sync.revise(delta, snapshot)

    async def adjudicate(self, question: str, chosen: str, rationale: str) -> Receipt:
        return self.sync.adjudicate(question, chosen, rationale)

    async def review_impact(
        self, cause: str, keep: Sequence[str], reopen: Sequence[str], rationale: str
    ) -> Receipt:
        return self.sync.review_impact(cause, keep, reopen, rationale)

    async def record_selection(
        self, refs: Sequence[str] = (), spans: Sequence[Span] = (), stage: str = "selection"
    ) -> Receipt:
        return self.sync.record_selection(refs, spans, stage)

    async def reconcile_capture(self, degraded: str, outcome: str, proof: str) -> Receipt:
        return self.sync.reconcile_capture(degraded, outcome, proof)

    def plan(self, max_steps: int = 30) -> ManualLoop:
        """The same loop; each step reads the local ledger synchronously."""
        return self.sync.plan(max_steps)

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

    async def report(self, as_of: int | None = None, actor: str | None = None) -> dict[str, Any]:
        return self.sync.report(as_of, actor)

    async def report_markdown(self, as_of: int | None = None, actor: str | None = None) -> str:
        return self.sync.report_markdown(as_of, actor)


class SessionContext:
    """`with review.session(...) as run` or `async with review.session(...) as run`."""

    def __init__(self, review: Review, factory: Callable[[], Session]) -> None:
        self._review = review
        self._factory = factory
        self._tokens: list[Any] = []
        self._remote_tokens: list[Any] = []

    def __enter__(self) -> Session:
        session = self._factory()
        self._tokens.append(self._review._current.set(session))
        self._remote_tokens.append(self._review._remote.set(session._remote))
        return session

    def __exit__(self, exc_type: object, *rest: object) -> None:
        session = self._review._current.get()
        token = self._tokens.pop()
        try:
            if session is not None:
                session._close(failed=exc_type is not None)
        finally:
            self._review._remote.reset(self._remote_tokens.pop())
            self._review._current.reset(token)

    async def __aenter__(self) -> AsyncSession:
        return AsyncSession(self.__enter__())

    async def __aexit__(self, *exc: object) -> None:
        self.__exit__(*exc)
