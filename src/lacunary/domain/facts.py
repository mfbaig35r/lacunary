"""Accepted facts: ordered, validated observations and decisions the engine consumes.

Facts record what was observed, in the order and shape it was observed. The engine interprets
sequences as sets where the semantics call for it; the fact itself is never normalized away, so an
exact retry compares equal and a changed retry does not.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lacunary.domain.model import (
    Completeness,
    DependencyRule,
    Document,
    Exclusion,
    Expected,
    Family,
    Manifest,
    Question,
    Scope,
    SourceCheck,
    Span,
    Unit,
)


@dataclass(frozen=True, slots=True)
class Provenance:
    """Who recorded a command, and from where. Envelope metadata stored with each event; it is
    not part of the fact and never changes coverage."""

    actor: str | None = None
    run_id: str | None = None
    producer: str | None = None
    role: str | None = None
    trace_id: str | None = None  # correlation only; traces never stand in for the ledger
    span_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Fact:
    """Common header. `seq` is the committed stream position; 0 means the ledger assigns it."""

    event_id: str
    scope: Scope
    snapshot: str
    seq: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class ManifestPublished(Fact):
    manifest: Manifest


@dataclass(frozen=True, slots=True)
class ManifestDelta:
    """Changes against the active snapshot's manifest (DB-02). Upserts replace members with the
    same ID in place and append new ones; removals drop them. A field left as None keeps the base
    value; a given value replaces it whole. Unchanged members are never restated."""

    remove_documents: tuple[str, ...] = ()
    upsert_documents: tuple[Document, ...] = ()
    remove_units: tuple[str, ...] = ()
    upsert_units: tuple[Unit, ...] = ()
    remove_questions: tuple[str, ...] = ()
    upsert_questions: tuple[Question, ...] = ()
    completeness: Completeness | None = None
    watermark: str | None = None
    exclusions: tuple[Exclusion, ...] | None = None
    expected: tuple[Expected, ...] | None = None
    unenumerated: tuple[str, ...] | None = None
    families: tuple[Family, ...] | None = None
    rules: tuple[DependencyRule, ...] | None = None
    checks: tuple[SourceCheck, ...] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ManifestRevised(Fact):
    """A new snapshot defined as a delta on the active one, which must be `base`."""

    base: str
    delta: ManifestDelta


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievalRecorded(Fact):
    """References a retrieval returned to its caller, as unit refs, verbatim spans or both."""

    refs: tuple[str, ...]
    spans: tuple[Span, ...] = ()
    cache: str | None = None
    """Cache version and provenance when the result came from a cache (OBS-04)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SelectionRecorded(Fact):
    """References a reranker or prompt builder kept, at a named stage. Selection is not delivery."""

    refs: tuple[str, ...]
    spans: tuple[Span, ...] = ()
    stage: str = "selection"
    cache: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryRecorded(Fact):
    """An acknowledged handoff at a boundary. `full` units arrived complete in this one request;
    `partial` units were truncated and are kept as diagnostics only (OBS-02)."""

    boundary: str
    full: tuple[str, ...]
    partial: tuple[str, ...]
    spans: tuple[Span, ...] = ()
    """Verbatim byte ranges the request carried. Spans are merged within this request only; a
    unit they cover completely counts as full, one they touch as partial (OBS-02)."""
    verified: bool = True
    """False for a client's own claim to have read something. A claim is kept but never credited:
    only the component that observed the handoff can establish delivery (ARC-03)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CallStarted(Fact):
    """An intent recorded before an instrumented call dispatches (controlled mode). Until a
    matching `CallEnded` arrives, the call's outcome is unknown."""

    call_id: str
    operation: str
    target: str
    parent: str | None = None
    logical: str | None = None  # the logical call this attempt belongs to (MOD-04)
    root: str | None = None  # the outermost call, across subagents
    attempt: int = 1
    parameters: str | None = None
    """A sanitized reference to the call's parameters, never their content."""
    model: str | None = None


class CallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    CANCELLED = "cancelled"
    ABANDONED = "abandoned"  # the caller stopped consuming an iterator early
    UNKNOWN = "unknown"  # reconciled without a trusted receipt, or not recordable


@dataclass(frozen=True, slots=True, kw_only=True)
class CallEnded(Fact):
    call_id: str
    status: CallStatus
    error_class: str | None = None
    returned: int | None = None  # references the call returned or delivered, when known
    truncated: bool = False
    cache: str | None = None


class Disposition(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"


@dataclass(frozen=True, slots=True)
class Absence:
    """An absence certificate (EVD-03): what was expected, under which rule revision, and the
    frozen set of documents examined. Every unit of those documents must be cited with a full
    delivery; a search that found nothing is not evidence of absence."""

    expected: str
    rule: str
    documents: tuple[str, ...]
    exceptions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Citation:
    """A cited unit and the delivery that put its full text in front of the assessor."""

    unit: str
    delivery: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AssessmentRecorded(Fact):
    assessment_id: str
    question: str
    disposition: Disposition
    evidence: tuple[Citation, ...]
    upstream: tuple[str, ...] = ()
    """Current assessments this answer relies on. If one reopens or is superseded, so does this."""
    actor: str | None = None  # from the trusted session, never from model output
    role: str | None = None
    evidence_policy: str | None = None
    conclusion: str | None = None
    """An opaque reference to the conclusion; its text stays with the host (GOV-01)."""
    adverse: bool = False
    """The review found an issue. The question still counts as analyzed; remediation is open."""
    model: str | None = None
    prompt: str | None = None
    run_id: str | None = None  # the session's run, for run-only views (MET-05)
    supersedes: str | None = None
    """The current answer this one deliberately replaces. Without it, a differing answer to an
    answered question is a conflict (EVD-04)."""
    absence: Absence | None = None
    cache: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AdjudicationRecorded(Fact):
    """A reviewer resolves a conflict by choosing one of the competing answers (EVD-04)."""

    question: str
    chosen: str
    rationale: str
    actor: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanRecorded(Fact):
    """One run of a manual planning loop: where it started, under which policy, the gaps it
    visited in order and why it stopped (PLN-01). The host chose what to execute."""

    started_seq: int
    policy: str
    gaps: tuple[str, ...]
    steps: int
    stop_reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RunStarted(Fact):
    """A session began recording (TXN-03, CFG-04): who, as what, under which resolved
    configuration (a redacted digest) and which component versions."""

    run_id: str
    actor: str
    role: str
    config_digest: str
    versions_digest: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RunEnded(Fact):
    """The run's end marker. A run without one is incomplete and must be reconciled."""

    run_id: str
    status: str  # "complete", or "error" when the session exited on an exception
    pending: int = 0  # controlled calls the run left without an outcome


@dataclass(frozen=True, slots=True, kw_only=True)
class ImpactReviewed(Fact):
    """A reviewer's decision on answers held because a change's reach exceeded the impact bound.
    Every question held for `cause` is either kept (its answer counts again) or reopened."""

    cause: str
    keep: tuple[str, ...]  # questions whose held answers stand
    reopen: tuple[str, ...]  # questions to reopen
    rationale: str
    actor: str | None = None  # from the trusted session


class SupersessionOutcome(StrEnum):
    SUPERSEDED = "superseded"  # the new answer named the old one in `supersedes`
    REPLACED = "replaced"  # an equivalent answer took its place; dependents carried over
    CONFLICT = "conflict"  # a disagreeing answer arrived; neither is current until adjudicated
    ADJUDICATED = "adjudicated"  # a reviewer chose another of the competing answers


@dataclass(frozen=True, slots=True, kw_only=True)
class AssessmentSuperseded(Fact):
    """Derived: an answer stopped being current because another answer arrived or was chosen.
    The ledger writes it in the same command as its cause; clients never submit one, and replay
    checks it against what the engine derives from the cause."""

    cause: str  # event ID of the fact that caused it
    question: str
    prior: str  # the assessment that stopped being current
    by: str  # the assessment that replaced it, or joined it in conflict
    outcome: SupersessionOutcome
    path: tuple[str, ...]  # the explanation chain


@dataclass(frozen=True, slots=True, kw_only=True)
class DependencyChanged(Fact):
    """Derived: an answer lost credit because something it depended on changed. One per reopened
    answer, written by the ledger in the same command as its cause and checked on replay."""

    cause: str
    question: str
    prior: str  # the assessment that was current
    codes: tuple[str, ...]  # ReopenCode values
    path: tuple[str, ...]  # from the original change to this question, one step per entry
    from_snapshot: str | None
    to_snapshot: str
    removed_units: tuple[str, ...] = ()
    added_units: tuple[str, ...] = ()


DERIVED = (AssessmentSuperseded, DependencyChanged)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryRefreshFailed(Fact):
    """An inventory refresh did not complete (INV-04). The previous snapshot stays active and is
    reported with a freshness warning until a new one is published."""

    watermark: str | None
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CaptureDegraded(Fact):
    """Capture is known to be incomplete from here: something happened that was not recorded."""

    reason: str
    missing: tuple[str, ...] = ()  # what is known to be missing, such as "submit call c-7"


@dataclass(frozen=True, slots=True, kw_only=True)
class CaptureReconciled(Fact):
    """A degradation was resolved, with the proof the host relied on."""

    degraded: str  # event ID of the CaptureDegraded fact
    outcome: str  # "recovered" when the missing facts were recorded since, "lost" otherwise
    proof: str
