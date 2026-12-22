"""Logical state of one scope's stream."""

from __future__ import annotations

from dataclasses import dataclass, field

from lacunary.domain import (
    AdjudicationRecorded,
    AssessmentRecord,
    CallStarted,
    CaptureDegraded,
    Document,
    Fact,
    Held,
    InventoryRefreshFailed,
    Manifest,
    PlanRecorded,
    Question,
    Reopen,
    RunStarted,
    Scope,
    Transition,
    Unit,
)


@dataclass(slots=True)
class ReviewState:
    """Everything the engine needs to continue a stream, and nothing it could fetch from outside.

    Callers treat it as a value: `apply_batch` works on a copy and returns the new state, so a
    rejected batch leaves the caller's state exactly as it was. The copy is O(state) per batch;
    that is the price of simplicity until a measured baseline says otherwise.
    """

    scope: Scope | None = None
    head: int = 0
    snapshot: str | None = None
    seen: dict[str, Fact] = field(default_factory=dict)

    # The active snapshot: its manifest as published, and its eligible membership.
    manifest: Manifest | None = None
    documents: dict[str, Document] = field(default_factory=dict)
    units: dict[str, Unit] = field(default_factory=dict)
    questions: dict[str, Question] = field(default_factory=dict)
    spanned_units: dict[str, tuple[Unit, ...]] = field(default_factory=dict)  # by document

    # Every unit alias ever published, bound for good to what it names.
    unit_identity: dict[str, tuple[str, str, int | None, int | None]] = field(default_factory=dict)

    # Exposure is historical and keyed by immutable alias; ratios intersect it with current units.
    retrieved: set[str] = field(default_factory=set)
    selected: set[str] = field(default_factory=set)
    delivered: set[str] = field(default_factory=set)
    partially_delivered: set[str] = field(default_factory=set)  # diagnostics only, never credit
    deliveries: dict[str, frozenset[str]] = field(default_factory=dict)
    latest_full: dict[str, str] = field(default_factory=dict)  # index: unit -> latest delivery
    claimed: set[str] = field(default_factory=set)  # client claims of reading; never credit

    assessments: dict[str, AssessmentRecord] = field(default_factory=dict)
    current: dict[str, str] = field(default_factory=dict)
    reopened: dict[str, Reopen] = field(default_factory=dict)
    held: dict[str, Held] = field(default_factory=dict)  # by question, awaiting impact review
    conflicts: dict[str, tuple[str, ...]] = field(default_factory=dict)  # competing answers
    adjudications: dict[str, AdjudicationRecorded] = field(default_factory=dict)
    downstream: dict[str, frozenset[str]] = field(default_factory=dict)  # reverse upstream index
    transition: Transition | None = None

    # Accepted facts by kind, and refs observed before any snapshot bound them. Never coverage.
    activity: dict[str, int] = field(default_factory=dict)
    unbound_refs: set[str] = field(default_factory=set)
    unmapped_spans: int = 0  # observed byte ranges that touched no unit

    # Controlled-mode intents: every call ever started, and those still without an end marker.
    started_calls: set[str] = field(default_factory=set)
    open_calls: dict[str, CallStarted] = field(default_factory=dict)
    degraded: dict[str, CaptureDegraded] = field(default_factory=dict)  # open, by event ID
    last_plan: PlanRecorded | None = None
    stale_inventory: InventoryRefreshFailed | None = None  # cleared by the next snapshot
    open_runs: dict[str, RunStarted] = field(default_factory=dict)  # runs without an end marker
    restricted: bool = False
    """True for a view computed over an authorized subset. Never persist or checkpoint one."""
    consequences: dict[str, Fact] = field(default_factory=dict, compare=False)
    """Derived facts the engine expects to see recorded, by event ID. The ledger records them in
    the same command as their cause, so none are outstanding between commands and checkpoints
    leave them out. Streams written before derived facts existed never record theirs."""

    def copy(self) -> ReviewState:
        return ReviewState(
            scope=self.scope,
            head=self.head,
            snapshot=self.snapshot,
            seen=dict(self.seen),
            manifest=self.manifest,
            documents=dict(self.documents),
            units=dict(self.units),
            questions=dict(self.questions),
            spanned_units=dict(self.spanned_units),
            unit_identity=dict(self.unit_identity),
            retrieved=set(self.retrieved),
            selected=set(self.selected),
            delivered=set(self.delivered),
            partially_delivered=set(self.partially_delivered),
            deliveries=dict(self.deliveries),
            latest_full=dict(self.latest_full),
            claimed=set(self.claimed),
            assessments=dict(self.assessments),
            current=dict(self.current),
            reopened=dict(self.reopened),
            held=dict(self.held),
            conflicts=dict(self.conflicts),
            adjudications=dict(self.adjudications),
            downstream=dict(self.downstream),
            transition=self.transition,
            activity=dict(self.activity),
            unbound_refs=set(self.unbound_refs),
            unmapped_spans=self.unmapped_spans,
            started_calls=set(self.started_calls),
            open_calls=dict(self.open_calls),
            degraded=dict(self.degraded),
            last_plan=self.last_plan,
            stale_inventory=self.stale_inventory,
            open_runs=dict(self.open_runs),
            restricted=self.restricted,
            consequences=dict(self.consequences),
        )
