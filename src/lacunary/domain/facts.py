"""Accepted facts: ordered, validated observations and decisions the engine consumes.

Facts record what was observed, in the order and shape it was observed. The engine interprets
sequences as sets where the semantics call for it; the fact itself is never normalized away, so an
exact retry compares equal and a changed retry does not.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lacunary.domain.model import Manifest, Scope, Span


@dataclass(frozen=True, slots=True)
class Provenance:
    """Who recorded a command, and from where. Envelope metadata stored with each event; it is
    not part of the fact and never changes coverage."""

    actor: str | None = None
    run_id: str | None = None
    producer: str | None = None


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


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievalRecorded(Fact):
    """References a retrieval returned to its caller, as unit refs, verbatim spans or both."""

    refs: tuple[str, ...]
    spans: tuple[Span, ...] = ()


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


@dataclass(frozen=True, slots=True, kw_only=True)
class CallStarted(Fact):
    """An intent recorded before an instrumented call dispatches (controlled mode). Until a
    matching `CallEnded` arrives, the call's outcome is unknown."""

    call_id: str
    operation: str
    target: str
    parent: str | None = None


class CallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"  # reconciled without a trusted receipt, or not recordable


@dataclass(frozen=True, slots=True, kw_only=True)
class CallEnded(Fact):
    call_id: str
    status: CallStatus
    error_class: str | None = None


class Disposition(StrEnum):
    PRESENT = "present"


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
