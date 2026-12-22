"""Inventory objects inside one scope: documents, units, questions and the manifest that binds them.

External identifiers are opaque strings. A unit alias names one immutable region of one document
revision; a changed revision gets a new alias (MOD-01, MOD-02).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

UNBOUND = ":unbound"
"""Snapshot marker for activity observed before any inventory is attached (PUR-02). Such facts
count as activity only; they never enter coverage. No published snapshot may use this ID."""


@dataclass(frozen=True, slots=True)
class Scope:
    """Access and ordering boundary. Every lookup, check and reference is partitioned by it."""

    tenant: str
    matter: str
    collection: str


APPLICABILITY_BLOCKER = ":applicability"
"""Blocker marker for a question whose applicability is not yet decided (INV-03)."""


class ParseState(StrEnum):
    PARSED = "parsed"
    PARTIAL = "partial"  # some regions mapped to units, others listed as unmapped
    UNPARSED = "unparsed"  # unreadable: counted once, never given invented units


class Completeness(StrEnum):
    """How completely the host enumerated the collection. Separate from parse quality: a complete
    enumeration can still contain unreadable files (INV-02)."""

    UNKNOWN = "unknown"
    PARTIAL = "partial"
    COMPLETE = "complete"


class Applicability(StrEnum):
    APPLICABLE = "applicable"
    INAPPLICABLE = "inapplicable"  # leaves the denominator; keeps its reason
    UNKNOWN = "unknown"  # stays in the denominator, blocked until decided


@dataclass(frozen=True, slots=True)
class Document:
    """One immutable document revision. When its canonical text is known, `length` is its size in
    UTF-8 bytes and `digest` the SHA-256 of those bytes; the text itself never enters the ledger."""

    id: str
    rev: str
    state: ParseState
    unmapped: tuple[str, ...] = ()
    """Locators of regions a partial parse could not map to units, such as "pages 4-6"."""
    length: int | None = None
    digest: str | None = None
    text_rev: str | None = None
    segmentation_rev: str | None = None


@dataclass(frozen=True, slots=True)
class Exclusion:
    """A supplied document deliberately left out of review. Its units are not eligible."""

    document: str
    reason: str
    actor: str
    decided_at: str
    expires: str | None = None
    weight: int | None = None
    """Known risk weight left out of scope, or None when unknown."""


@dataclass(frozen=True, slots=True)
class Expected:
    """A document the inventory says should exist but was not supplied, such as a referenced
    schedule. Counted apart from supplied documents; questions may be blocked by it."""

    id: str
    description: str


@dataclass(frozen=True, slots=True)
class Unit:
    """A canonical reviewable region, bound to one document revision.

    With offsets, the unit is the half-open byte range `[start, end)` of the document's canonical
    UTF-8 text, and delivered spans establish full coverage. Without them, the host's own unit
    acknowledgments are trusted, as in the projection/1 fixtures. A locator is for display only and
    never establishes coverage (MOD-02).
    """

    ref: str
    doc: str
    rev: str
    weight: int = 1
    weight_basis: str | None = None
    """What resolved the weight: category, materiality, an override, or "default" (MET-03)."""
    start: int | None = None
    end: int | None = None
    locator: str | None = None

    @property
    def spanned(self) -> bool:
        return self.start is not None and self.end is not None

    @property
    def identity(self) -> tuple[str, str, int | None, int | None]:
        """Everything an alias stands for. Reusing an alias for anything else is an error."""
        return (self.doc, self.rev, self.start, self.end)


@dataclass(frozen=True, slots=True)
class ChunkMapping:
    """Host chunks resolved to verbatim spans, with a reason for every chunk that could not be
    resolved exactly (EXT-01). Nothing unresolved is guessed at."""

    spans: tuple[Span, ...]
    problems: tuple[tuple[str, str], ...] = ()  # (chunk id, reason)


@dataclass(frozen=True, slots=True, order=True)
class Span:
    """A verbatim byte range `[start, end)` of one document revision's canonical text. Summaries,
    paraphrases and synthetic text are never spans."""

    document: str
    rev: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Question:
    """One answerable obligation: an objective asked of a subject, with its evidence needs.

    `requires` lists the unit aliases a qualifying answer must cite. `blocked_by` lists documents
    whose unavailability prevents any answer.
    """

    key: str
    subject: str
    objective: str
    requires: tuple[str, ...]
    blocked_by: tuple[str, ...]
    weight: int = 1
    weight_basis: str | None = None
    category: str | None = None
    """A host grouping for filters and reports, such as "change of control"."""
    applicability: Applicability = Applicability.APPLICABLE
    applicability_reason: str | None = None

    @property
    def eligible(self) -> bool:
        return self.applicability is not Applicability.INAPPLICABLE

    @property
    def blockers(self) -> tuple[str, ...]:
        """Documents, missing items or an undecided applicability that prevent an answer."""
        undecided = self.applicability is Applicability.UNKNOWN
        return (*self.blocked_by, APPLICABILITY_BLOCKER) if undecided else self.blocked_by

    def same_definition(self, other: Question) -> bool:
        """True when an answer to `other` still answers this one. Weight alone never reopens."""
        return (
            self.subject == other.subject
            and self.objective == other.objective
            and set(self.requires) == set(other.requires)
            and set(self.blocked_by) == set(other.blocked_by)
            and self.applicability == other.applicability
        )


@dataclass(frozen=True, slots=True)
class Family:
    """Documents reviewed together, such as an agreement with its amendments and schedules.
    Members may be expected but missing. A question whose subject is a family depends on all of
    it: any change to a member reopens the question unless a dependency rule says otherwise."""

    id: str
    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DependencyRule:
    """A reviewed statement of reach: a change to `document` in this snapshot can affect only the
    questions in `affects`. Without one, the reach of a change is unknown (DEP-02)."""

    document: str
    affects: tuple[str, ...]
    reviewed_by: str


@dataclass(frozen=True, slots=True)
class SourceCheck:
    """A sampled validation of the source: split quality, duplicate detection, classification or
    member resolution (INV-05). A failed check freezes activation of the manifest."""

    name: str
    passed: bool
    sample: int
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class Manifest:
    """Normalized membership of a snapshot, as published, in the order received.

    `completeness` has no default: whoever publishes an inventory must say how complete it is.
    """

    documents: tuple[Document, ...]
    units: tuple[Unit, ...]
    questions: tuple[Question, ...]
    completeness: Completeness
    watermark: str | None = None
    exclusions: tuple[Exclusion, ...] = ()
    expected: tuple[Expected, ...] = ()
    unenumerated: tuple[str, ...] = ()
    """Candidate items the host knows of but could not enumerate. Requires a non-complete
    inventory."""
    families: tuple[Family, ...] = ()
    rules: tuple[DependencyRule, ...] = ()
    checks: tuple[SourceCheck, ...] = ()
