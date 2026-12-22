"""Values the host's extractors return and the SDK reports back."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from lacunary.domain import Absence, ChunkMapping, Span


class Mode(StrEnum):
    OBSERVE = "observe"  # host behavior wins; capture problems are signaled, never raised
    CONTROLLED = "controlled"  # no session or no durable record means the call fails


@dataclass(frozen=True, slots=True)
class Call:
    """What a receipt extractor sees: the instrumented call's arguments and its response."""

    call_id: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    response: Any


@dataclass(frozen=True, slots=True)
class Handoff:
    """What the host confirms reached the boundary in one request, in any mix of forms:

    - `full` and `partial` unit refs, when the host has already checked coverage itself;
    - `spans`, verbatim byte ranges, from which Lacunary works out full and partial units;
    - `chunks`, host chunk IDs sent verbatim and complete, resolved through the decorator's
      `chunk_map`. Send a truncated chunk as a shorter span instead.
    """

    full: Sequence[str] = ()
    partial: Sequence[str] = ()
    spans: Sequence[Span] = ()
    chunks: Sequence[str] = ()
    claimed: bool = False
    """True when this is the client's own claim of what it read, not an observed handoff. It is
    recorded as unverified and earns no delivery credit (ARC-03)."""
    cache: str | None = None
    """Set when the answer came from a cache: no new delivery is recorded (OBS-04)."""


class ChunkMap(Protocol):
    """Resolves host chunk IDs to verbatim spans, such as `lacunary.providers.LocalExport`."""

    def map_chunks(self, chunk_ids: Sequence[str]) -> ChunkMapping: ...


@dataclass(frozen=True, slots=True)
class Assessment:
    """A structured answer: which question, and every unit it relied on."""

    question: str
    cites: Sequence[str]
    disposition: str = "present"
    conclusion: str | None = None
    """An opaque reference to the conclusion, such as a row ID in the host's store."""
    adverse: bool = False
    """True when the review found an issue. The question still counts as analyzed."""
    evidence_policy: str | None = None
    upstream: Sequence[str] = ()
    """Assessment IDs of current answers this one relies on."""
    model: str | None = None
    prompt: str | None = None
    supersedes: str | None = None
    """The current answer this one deliberately replaces. A differing answer without it is a
    conflict for a reviewer to adjudicate."""
    absence: Absence | None = None
    """For an "absent" disposition: the certificate. `cites` must list every examined unit."""
    cache: str | None = None


@dataclass(frozen=True, slots=True)
class Health:
    """Capture health for one handle. Anything but zeros outside `accepted` and `deduplicated`
    means coverage may be incomplete."""

    accepted: int = 0
    deduplicated: int = 0
    rejected: int = 0
    failed: int = 0
    no_session: int = 0
    unknown_receipts: int = 0
    unresolved_chunks: int = 0
    cache_hits: int = 0
    nested_deduplicated: int = 0
    retried: int = 0
    truncated_captures: int = 0
    duplicate_instrumentation: int = 0
    pending_at_exit: int = 0
    capture_unknown: bool = False
    """True when capture problems sit in host markers outside the ledger: rely on nothing until
    `Review.reconcile_host_markers` has moved them in."""
    last_problem: str | None = None
    problems: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What this host's wiring can establish (EXT-02). Each capability is independent."""

    activity: bool  # something observes calls: observed activity counts
    percentages: bool  # a complete inventory is active: coverage percentages
    delivery: bool  # a receipt extractor sees the final request: delivery coverage
    objective_coverage: bool  # typed answers are extracted: question coverage
    execution: bool  # an executor can act on a gap; otherwise Lacunary only recommends
    notes: tuple[str, ...] = ()


class CaptureError(RuntimeError):
    """Controlled mode could not establish a durable record, so the call must not count."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
