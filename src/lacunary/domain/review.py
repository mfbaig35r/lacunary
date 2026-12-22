"""What the engine reports about the remaining work: question status, reopen reasons, gaps and the
next recommended operation (GAP-01..GAP-03, DEP-01)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lacunary.domain.facts import Absence, Citation
from lacunary.domain.metrics import Coverage
from lacunary.domain.model import Completeness, Exclusion, Expected, Scope


class Status(StrEnum):
    """Primary status, assigned in this order of precedence. Counts reconcile to the question
    denominator. `conflict` needs competing dispositions, which the first slice does not accept."""

    BLOCKED = "blocked"
    CONFLICT = "conflict"
    CURRENT = "current"
    STALE = "stale"
    PARTIAL = "partial"  # some required unit has full delivery, no current answer
    UNTOUCHED = "untouched"


class ReopenCode(StrEnum):
    DEPENDENCY_CHANGED = "DEPENDENCY_CHANGED"  # required unit versions changed
    DEFINITION_CHANGED = "DEFINITION_CHANGED"
    NEWLY_BLOCKED = "NEWLY_BLOCKED"
    FAMILY_CHANGED = "FAMILY_CHANGED"  # a family member changed and its reach is unknown
    RULE_AFFECTED = "RULE_AFFECTED"  # a reviewed dependency rule names this question
    UPSTREAM_CHANGED = "UPSTREAM_CHANGED"  # an answer this one relied on reopened or changed
    EXAMINED_CHANGED = "EXAMINED_CHANGED"  # a document an absence certificate examined changed
    IMPACT_BOUND = "IMPACT_BOUND"  # held when the impact bound was reached; a reviewer reopened it


class DependencyKind(StrEnum):
    UNIT = "unit"
    DELIVERY = "delivery"
    OBJECTIVE = "objective"
    SUBJECT = "subject"
    DOCUMENT = "document"  # a family member, as document@revision
    EXPECTED = "expected"  # a family member that is expected but missing
    ASSESSMENT = "assessment"


@dataclass(frozen=True, slots=True)
class Dependency:
    """One typed edge from an assessment to something it relies on (DEP-01)."""

    kind: DependencyKind
    target: str


class Operation(StrEnum):
    ADJUDICATE = "adjudicate"  # competing current answers need a reviewer's decision
    RESOLVE_APPLICABILITY = "resolve_applicability"  # decide whether the question applies
    OBTAIN_MISSING = "obtain_missing"  # supply an expected document that is missing
    REPAIR_SOURCE = "repair_source"  # make an unreadable or partly parsed document usable
    DELIVER_UNITS = "deliver_units"  # put exact versioned units in front of the assessor
    ASSESS = "assess"  # evidence is complete; record a qualifying answer
    REVIEW_IMPACT = "review_impact"  # a change's reach exceeded the bound; a reviewer must decide


@dataclass(frozen=True, slots=True)
class Held:
    """A current answer set aside because a change's reach exceeded the policy bound (DEP-03). It
    does not count until a reviewer keeps or reopens it with `impact.reviewed`."""

    cause: str  # event ID of the change
    assessment: str
    seq: int


@dataclass(frozen=True, slots=True)
class Reopen:
    """Why a previously current answer lost credit, and what changed under it."""

    question: str
    prior_assessment: str
    codes: tuple[ReopenCode, ...]
    seq: int
    from_snapshot: str | None
    to_snapshot: str
    removed_units: tuple[str, ...]
    added_units: tuple[str, ...]
    path: tuple[str, ...] = ()
    """The chain from the original change to this question, one step per entry."""


@dataclass(frozen=True, slots=True)
class Score:
    """A recommendation score, kept apart from the raw risk weight (GAP-05). Every contribution
    is shown, with the ranker's version, the scale and how ties are broken."""

    value: float
    contributions: dict[str, float]
    ranker: str
    scale: str
    tie_break: str


@dataclass(frozen=True, slots=True)
class Gap:
    id: str
    snapshot: str
    seq: int
    question: str
    subject: str
    objective: str
    status: Status
    weight: int
    operation: Operation
    missing_units: tuple[str, ...]
    reusable_units: tuple[str, ...]
    blockers: tuple[str, ...]
    reopen: Reopen | None
    reason: str
    urgency: str = "open"
    """"reopened" when a prior answer was invalidated, "blocked" when no action can close it yet,
    otherwise "open". Ranking still follows risk weight first."""
    estimated_work: int | None = None
    """Operations still needed: one delivery if units are missing, plus one assessment. None
    while blocked, because the repair is outside Lacunary."""
    category: str | None = None
    score: Score | None = None


@dataclass(frozen=True, slots=True)
class GapQuery:
    """Filters for a page of gaps (GAP-04). Empty fields do not filter."""

    categories: tuple[str, ...] = ()
    subjects: tuple[str, ...] = ()
    objectives: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    min_weight: int = 0
    actor: str | None = None
    """Gaps whose last answer came from this actor (reopened or contested work)."""
    reopened_since: int = 0
    """Only gaps reopened at or after this position."""


@dataclass(frozen=True, slots=True)
class RunView:
    """Run-only coverage (MET-05): questions this run answered against the declared scope, with
    answers inherited from other runs shown separately."""

    run_id: str
    completed: Coverage
    completed_questions: tuple[str, ...]
    inherited: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Ranked:
    actionable: tuple[Gap, ...]
    blocked: tuple[Gap, ...]


@dataclass(frozen=True, slots=True)
class NextAction:
    """One nonbinding recommendation. The host decides whether to run it (PLN-01)."""

    gap: Gap | None
    stop_reason: str | None
    blocked: tuple[Gap, ...]


@dataclass(frozen=True, slots=True)
class Inventory:
    """Denominator health for the active snapshot (INV-02, INV-03)."""

    completeness: Completeness
    watermark: str | None
    documents: dict[str, int]  # supplied documents by parse state
    partial_regions: dict[str, tuple[str, ...]]
    excluded: tuple[Exclusion, ...]
    excluded_weight: int  # known weight only
    excluded_weight_unknown: int  # exclusions whose weight is unknown
    expected_missing: tuple[Expected, ...]
    inapplicable: dict[str, str | None]  # question -> reason
    undecided: tuple[str, ...]  # questions with unknown applicability
    unenumerated: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ObjectiveCoverage:
    """Coverage for one objective. Both sides are restricted to the units its eligible questions
    require; `mapping` says how that set was formed and whether it can be relied on (MET-02)."""

    objective: str
    units: tuple[str, ...]
    retrieved: Coverage
    selected: Coverage
    delivered: Coverage
    analyzed: Coverage
    questions: Coverage
    mapping: str
    mapping_complete: bool


@dataclass(frozen=True, slots=True)
class Summary:
    scope: Scope | None
    seq: int
    snapshot: str | None
    retrieved: Coverage
    selected: Coverage
    delivered: Coverage
    analyzed: Coverage
    questions: Coverage
    current: dict[str, str]
    stale: tuple[str, ...]
    statuses: dict[str, Status]
    activity: dict[str, int]
    unbound_refs: int
    open_calls: tuple[str, ...]
    inventory: Inventory | None
    unmapped_spans: int
    transition: Transition | None
    degraded: tuple[str, ...]  # open capture degradations, by event ID
    conflicts: dict[str, tuple[str, ...]]  # questions with competing current answers
    claimed: int  # units a client claimed to have read; unverified, never credited
    adverse: tuple[str, ...]  # current answers that found an issue; remediation is open


@dataclass(frozen=True, slots=True)
class AssessmentRecord:
    """An accepted answer as it stood when recorded. History is never rewritten."""

    assessment_id: str
    question: str
    seq: int
    snapshot: str
    evidence: tuple[Citation, ...]
    dependencies: tuple[Dependency, ...] = ()
    actor: str | None = None
    role: str | None = None
    conclusion: str | None = None
    adverse: bool = False
    model: str | None = None
    prompt: str | None = None
    evidence_policy: str | None = None
    run_id: str | None = None
    disposition: str = "present"
    absence: Absence | None = None
    cache: str | None = None


@dataclass(frozen=True, slots=True)
class Transition:
    """What the last snapshot change did, against the snapshot before it (DEP-01 step 4)."""

    from_snapshot: str | None
    to_snapshot: str
    seq: int
    documents_revised: tuple[str, ...]
    documents_added: tuple[str, ...]
    documents_removed: tuple[str, ...]
    units_before: int
    units_after: int
    questions_before: int
    questions_after: int
    reopened: tuple[str, ...]
    unit_weight_before: int = 0
    unit_weight_after: int = 0
    question_weight_before: int = 0
    question_weight_after: int = 0
    impact_bound_reached: bool = False


@dataclass(frozen=True, slots=True)
class Explanation:
    question: str
    status: Status
    requires: tuple[str, ...]
    delivered: tuple[str, ...]
    blockers: tuple[str, ...]
    current: AssessmentRecord | None
    history: tuple[AssessmentRecord, ...]
    reopen: Reopen | None
