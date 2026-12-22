"""Deterministic transitions: ordered facts in, next state out. No clocks, I/O or randomness."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import TypeVar

from lacunary.domain import (
    DERIVED,
    AdjudicationRecorded,
    AssessmentRecord,
    AssessmentRecorded,
    AssessmentSuperseded,
    CallEnded,
    CallStarted,
    CaptureDegraded,
    CaptureReconciled,
    Completeness,
    DeliveryRecorded,
    DependencyChanged,
    Disposition,
    ErrorCode,
    Fact,
    ImpactReviewed,
    InventoryRefreshFailed,
    ManifestPublished,
    ManifestRevised,
    ParseState,
    PlanRecorded,
    Question,
    Rejected,
    Reopen,
    ReopenCode,
    RetrievalRecorded,
    RunEnded,
    RunStarted,
    SelectionRecorded,
    SupersessionOutcome,
    Transition,
)
from lacunary.domain.model import (
    UNBOUND,
    Applicability,
    DependencyRule,
    Document,
    Exclusion,
    Expected,
    Manifest,
    Span,
    Unit,
)
from lacunary.engine.dependencies import (
    direct_reasons,
    edges,
    examined_changes,
    family_changes,
    hold_for_review,
    propagate,
)
from lacunary.engine.evidence import check_absence, equivalent
from lacunary.engine.manifests import DeltaError, apply_delta
from lacunary.engine.policy import DEFAULT_POLICY, Policy
from lacunary.engine.state import ReviewState

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Applied:
    """The result of one atomic batch."""

    state: ReviewState
    accepted: tuple[str, ...]
    deduplicated: tuple[str, ...]
    reopened: tuple[Reopen, ...]
    derived: tuple[str, ...] = ()  # derived facts appended after the batch, in record mode


def apply_batch(
    state: ReviewState,
    facts: Iterable[Fact],
    policy: Policy = DEFAULT_POLICY,
    *,
    record: bool = False,
) -> Applied:
    """Apply ordered facts atomically under a policy. Raises `Rejected` and leaves `state`
    untouched if any fact is invalid. An exact retry of an accepted fact is skipped.

    Applying a fact can derive `assessment.superseded` and `dependency.changed` facts. With
    `record`, as when committing a command, the batch may not contain derived facts: the engine
    appends the ones it derives after the batch, in order, at the next positions. Without it, as
    when replaying a log, derived facts are accepted only if they match what was derived."""
    facts = list(facts)
    if len(facts) > policy.max_batch:
        raise Rejected(
            ErrorCode.BATCH_TOO_LARGE, None, f"{len(facts)} facts exceed {policy.max_batch}"
        )
    nxt = state.copy()
    accepted: list[str] = []
    deduplicated: list[str] = []
    reopened: list[Reopen] = []

    def step(fact: Fact) -> bool:
        if not _admit(nxt, fact):
            return False
        reopens = _apply(nxt, fact, policy)
        reopened.extend(reopens)
        for reopen in reopens:
            _dependency_changed(nxt, fact, reopen)
        kind = _KINDS.get(type(fact))
        if kind is not None:  # derived facts are consequences, not activity
            nxt.activity[kind] = nxt.activity.get(kind, 0) + 1
        nxt.seen[fact.event_id] = fact
        nxt.head = fact.seq
        return True

    for fact in facts:
        if record and isinstance(fact, DERIVED):
            raise Rejected(ErrorCode.DERIVED_FACT, fact.event_id, "only the ledger records it")
        (accepted if step(fact) else deduplicated).append(fact.event_id)
    derived: list[str] = []
    if record:
        pending = [f for key, f in nxt.consequences.items() if key not in state.consequences]
        for consequence in pending:
            step(replace(consequence, seq=nxt.head + 1))
            derived.append(consequence.event_id)
    return Applied(nxt, tuple(accepted), tuple(deduplicated), tuple(reopened), tuple(derived))


def _admit(state: ReviewState, fact: Fact) -> bool:
    """Stream-level checks. False means an exact duplicate of an accepted fact."""
    if state.scope is None:
        state.scope = fact.scope
    _require(
        fact.scope == state.scope, ErrorCode.WRONG_SCOPE, fact, "fact belongs to another scope"
    )
    prior = state.seen.get(fact.event_id)
    if prior is not None:
        _require(prior == fact, ErrorCode.EVENT_ID_CONFLICT, fact, "event ID reused")
        return False
    _require(fact.seq == state.head + 1, ErrorCode.SEQUENCE, fact, f"expected seq {state.head + 1}")
    if isinstance(
        fact,
        AssessmentSuperseded
        | DependencyChanged
        | CallStarted
        | CallEnded
        | CaptureDegraded
        | CaptureReconciled
        | PlanRecorded
        | InventoryRefreshFailed
        | RunStarted
        | RunEnded,
    ):
        pass  # markers stay with the snapshot they began under, even after it retires
    elif isinstance(fact, ManifestPublished | ManifestRevised):
        _require(fact.snapshot != UNBOUND, ErrorCode.RESERVED_SNAPSHOT, fact, fact.snapshot)
    elif fact.snapshot == UNBOUND:
        _require(
            isinstance(fact, RetrievalRecorded | SelectionRecorded | DeliveryRecorded),
            ErrorCode.STALE_SNAPSHOT,
            fact,
            "an assessment needs a published snapshot",
        )
    else:
        _require(
            fact.snapshot == state.snapshot,
            ErrorCode.STALE_SNAPSHOT,
            fact,
            f"active snapshot is {state.snapshot}",
        )
    return True


def _apply(state: ReviewState, fact: Fact, policy: Policy) -> list[Reopen]:
    match fact:
        case ManifestPublished():
            return _publish(state, fact, fact.manifest, policy)
        case ManifestRevised():
            _require(
                state.manifest is not None and fact.base == state.snapshot,
                ErrorCode.STALE_SNAPSHOT,
                fact,
                f"a delta must apply to the active snapshot {state.snapshot}",
            )
            assert state.manifest is not None
            try:
                manifest = apply_delta(state.manifest, fact.delta)
            except DeltaError as exc:
                raise Rejected(ErrorCode.INVALID_MANIFEST, fact.event_id, str(exc)) from exc
            return _publish(state, fact, manifest, policy)
        case AdjudicationRecorded():
            _adjudicate(state, fact)
        case ImpactReviewed():
            return _review_impact(state, fact)
        case AssessmentSuperseded() | DependencyChanged():
            expected = state.consequences.pop(fact.event_id, None)
            _require(
                expected == replace(fact, seq=0),
                ErrorCode.DERIVED_MISMATCH,
                fact,
                f"{fact.event_id} is not what the engine derived from {fact.cause}",
            )
        case RetrievalRecorded():
            _retrieve(state, fact)
        case SelectionRecorded():
            _select(state, fact)
        case DeliveryRecorded():
            _deliver(state, fact, policy)
        case AssessmentRecorded():
            return _assess(state, fact, policy)
        case CallStarted():
            _require(
                fact.call_id not in state.started_calls,
                ErrorCode.DUPLICATE_CALL,
                fact,
                fact.call_id,
            )
            state.started_calls.add(fact.call_id)
            state.open_calls[fact.call_id] = fact
        case CallEnded():
            _require(fact.call_id in state.open_calls, ErrorCode.UNKNOWN_CALL, fact, fact.call_id)
            del state.open_calls[fact.call_id]
        case CaptureDegraded():
            state.degraded[fact.event_id] = fact
        case PlanRecorded():
            state.last_plan = fact
        case InventoryRefreshFailed():
            state.stale_inventory = fact
        case RunStarted():
            state.open_runs[fact.run_id] = fact
        case RunEnded():
            _require(fact.run_id in state.open_runs, ErrorCode.UNKNOWN_RUN, fact, fact.run_id)
            del state.open_runs[fact.run_id]
        case CaptureReconciled():
            _require(
                fact.degraded in state.degraded,
                ErrorCode.UNKNOWN_DEGRADATION,
                fact,
                f"{fact.degraded} is not an open capture degradation",
            )
            _require(
                fact.outcome in ("recovered", "lost"),
                ErrorCode.SCHEMA,
                fact,
                "outcome must be recovered or lost",
            )
            del state.degraded[fact.degraded]
        case _:
            raise TypeError(f"unsupported fact type {type(fact).__name__}")
    return []


def _publish(state: ReviewState, fact: Fact, manifest: Manifest, policy: Policy) -> list[Reopen]:
    failed = [c.name for c in manifest.checks if not c.passed]
    _require(not failed, ErrorCode.CHECKS_FAILED, fact, f"activation frozen: {', '.join(failed)}")
    units = _index(manifest.units, lambda u: u.ref, ErrorCode.DUPLICATE_UNIT, fact)
    questions = _index(manifest.questions, lambda q: q.key, ErrorCode.DUPLICATE_QUESTION, fact)
    documents = _index(manifest.documents, lambda d: d.id, ErrorCode.DUPLICATE_DOCUMENT, fact)

    expected = _index(manifest.expected, lambda e: e.id, ErrorCode.DUPLICATE_DOCUMENT, fact)
    excluded = _index(manifest.exclusions, lambda x: x.document, ErrorCode.DUPLICATE_DOCUMENT, fact)

    # Hot loops over the whole inventory: messages are formatted only when a check fails.
    identities = state.unit_identity
    for unit in manifest.units:
        identity = unit.identity
        bound = identities.setdefault(unit.ref, identity)
        if bound != identity:
            _require(False, ErrorCode.REUSED_UNIT, fact, f"{unit.ref} names {bound}")
        doc = documents.get(unit.doc)
        if doc is None or doc.rev != unit.rev or doc.state is ParseState.UNPARSED:
            _require(
                False,
                ErrorCode.BAD_REVISION,
                fact,
                f"{unit.ref} needs parsed {unit.doc}@{unit.rev}",
            )
        if unit.doc in excluded:
            _require(False, ErrorCode.EXCLUDED_MEMBER, fact, unit.ref)
    known_documents = documents.keys() | expected.keys()
    for question in manifest.questions:
        if not all(ref in units for ref in question.requires):
            _require(False, ErrorCode.UNKNOWN_UNIT, fact, question.key)
        if not all(doc in known_documents for doc in question.blocked_by):
            _require(False, ErrorCode.UNKNOWN_DOCUMENT, fact, question.key)
    _check_accounting(manifest, documents, expected, excluded, fact)
    _check_offsets(manifest, documents, fact)
    rules = _check_dependencies(manifest, documents, expected, questions, fact)
    questions = {key: q for key, q in questions.items() if q.eligible}

    changes = family_changes(state.manifest, manifest)
    reopened: list[Reopen] = []
    invalidated: list[tuple[str, tuple[str, ...]]] = []
    for key, assessment_id in list(state.current.items()):
        old, new = state.questions[key], questions.get(key)
        if new is None:
            del state.current[key]
            invalidated.append((assessment_id, (f"{key} left the review scope",)))
            continue
        codes, path = direct_reasons(old, new, changes, rules)
        examined = examined_changes(state.assessments[assessment_id], state.documents, documents)
        if examined:
            codes, path = (*codes, ReopenCode.EXAMINED_CHANGED), (*path, *examined)
        if not codes:
            continue
        del state.current[key]
        reopen = _reopen(old, new, assessment_id, fact, state.snapshot, codes, path)
        state.reopened[key] = reopen
        reopened.append(reopen)
        invalidated.append((assessment_id, (*path, f"{key} reopened")))
    for key, held in list(state.held.items()):
        # An answer held for review whose own question changed reopens for that change, so a
        # reviewer can never keep an answer to a question that is no longer the same.
        old, new = state.questions[key], questions.get(key)
        codes, path = direct_reasons(old, new, changes, rules) if new else ((), ())
        if new is None or codes:
            del state.held[key]
        if new is not None and codes:
            reopen = _reopen(old, new, held.assessment, fact, state.snapshot, codes, path)
            state.reopened[key] = reopen
            reopened.append(reopen)
    for key, competing in list(state.conflicts.items()):
        old, new = state.questions[key], questions.get(key)
        codes, path = direct_reasons(old, new, changes, rules) if new else ((), ())
        if new is None or codes:
            del state.conflicts[key]
            if new is not None:
                state.reopened[key] = _reopen(
                    old, new, competing[0], fact, state.snapshot, codes, path
                )
    spread, overflow = propagate(state, invalidated, fact, state.snapshot, policy.max_impact)
    reopened += spread
    if overflow:
        hold_for_review(state, fact)
    state.reopened = {k: r for k, r in state.reopened.items() if k in questions}
    state.transition = _transition(state, fact, manifest, units, questions, reopened, overflow)

    state.snapshot = fact.snapshot
    state.stale_inventory = None
    bind_membership(state, manifest)
    return reopened


def bind_membership(state: ReviewState, manifest: Manifest) -> None:
    """Derive the active snapshot's eligible membership from its manifest."""
    state.manifest = manifest
    state.documents = {d.id: d for d in manifest.documents}
    state.units = {u.ref: u for u in manifest.units}
    state.questions = {q.key: q for q in manifest.questions if q.eligible}
    state.spanned_units = {}
    for unit in manifest.units:
        if unit.spanned:
            state.spanned_units[unit.doc] = (*state.spanned_units.get(unit.doc, ()), unit)


def _check_offsets(manifest: Manifest, documents: dict[str, Document], fact: Fact) -> None:
    """Offsets are half-open UTF-8 byte ranges inside a document of known length (MOD-02)."""
    for unit in manifest.units:
        _require(
            (unit.start is None) == (unit.end is None),
            ErrorCode.INVALID_MANIFEST,
            fact,
            f"{unit.ref} needs both offsets or neither",
        )
        if unit.start is None or unit.end is None:
            continue
        length = documents[unit.doc].length
        _require(
            length is not None and 0 <= unit.start < unit.end <= length,
            ErrorCode.INVALID_MANIFEST,
            fact,
            f"{unit.ref} spans [{unit.start}, {unit.end}) outside {unit.doc} of length {length}",
        )


def _check_accounting(
    manifest: Manifest,
    documents: dict[str, Document],
    expected: dict[str, Expected],
    excluded: dict[str, Exclusion],
    fact: Fact,
) -> None:
    """Document accounting rules that keep the denominator honest (INV-02, INV-03)."""
    _require(
        not documents.keys() & expected.keys(),
        ErrorCode.DUPLICATE_DOCUMENT,
        fact,
        "a supplied document cannot also be expected but missing",
    )
    _require(
        excluded.keys() <= documents.keys(),
        ErrorCode.UNKNOWN_DOCUMENT,
        fact,
        "an exclusion names a document that was not supplied",
    )
    for doc in documents.values():
        _require(
            not doc.unmapped or doc.state is ParseState.PARTIAL,
            ErrorCode.INVALID_MANIFEST,
            fact,
            f"{doc.id} lists unmapped regions but is not partially parsed",
        )
    _require(
        not manifest.unenumerated or manifest.completeness is not Completeness.COMPLETE,
        ErrorCode.INVALID_MANIFEST,
        fact,
        "a complete inventory cannot list unenumerated candidates",
    )
    for question in manifest.questions:
        _require(
            question.applicability is Applicability.APPLICABLE
            or bool(question.applicability_reason),
            ErrorCode.INVALID_MANIFEST,
            fact,
            f"{question.key} needs a reason for its applicability decision",
        )


def _reopen(
    old: Question,
    new: Question,
    assessment_id: str,
    fact: Fact,
    prior_snapshot: str | None,
    codes: tuple[ReopenCode, ...],
    path: tuple[str, ...],
) -> Reopen:
    return Reopen(
        question=new.key,
        prior_assessment=assessment_id,
        codes=codes,
        seq=fact.seq,
        from_snapshot=prior_snapshot,
        to_snapshot=fact.snapshot,
        removed_units=tuple(r for r in old.requires if r not in new.requires),
        added_units=tuple(r for r in new.requires if r not in old.requires),
        path=path,
    )


def _transition(
    state: ReviewState,
    fact: Fact,
    manifest: Manifest,
    units: dict[str, Unit],
    questions: dict[str, Question],
    reopened: list[Reopen],
    overflow: bool,
) -> Transition:
    before = {d.id: d.rev for d in state.manifest.documents} if state.manifest else {}
    after = {d.id: d.rev for d in manifest.documents}
    return Transition(
        from_snapshot=state.snapshot,
        to_snapshot=fact.snapshot,
        seq=fact.seq,
        documents_revised=tuple(d for d in after if d in before and before[d] != after[d]),
        documents_added=tuple(d for d in after if d not in before),
        documents_removed=tuple(d for d in before if d not in after),
        units_before=len(state.units),
        units_after=len(units),
        questions_before=len(state.questions),
        questions_after=len(questions),
        reopened=tuple(r.question for r in reopened),
        unit_weight_before=sum(u.weight for u in state.units.values()),
        unit_weight_after=sum(u.weight for u in units.values()),
        question_weight_before=sum(q.weight for q in state.questions.values()),
        question_weight_after=sum(q.weight for q in questions.values()),
        impact_bound_reached=overflow,
    )


def _check_dependencies(
    manifest: Manifest,
    documents: dict[str, Document],
    expected: dict[str, Expected],
    questions: dict[str, Question],
    fact: Fact,
) -> dict[str, DependencyRule]:
    """Families name supplied or expected documents; rules name a supplied document and real
    questions. Returns the rules by document."""
    _index(manifest.families, lambda f: f.id, ErrorCode.INVALID_MANIFEST, fact)
    for family in manifest.families:
        _require(
            set(family.members) <= documents.keys() | expected.keys(),
            ErrorCode.UNKNOWN_DOCUMENT,
            fact,
            f"family {family.id} names an unknown member",
        )
    rules = _index(manifest.rules, lambda r: r.document, ErrorCode.INVALID_MANIFEST, fact)
    for rule in manifest.rules:
        _require(rule.document in documents, ErrorCode.UNKNOWN_DOCUMENT, fact, rule.document)
        _require(
            set(rule.affects) <= questions.keys(),
            ErrorCode.INVALID_MANIFEST,
            fact,
            f"the rule for {rule.document} names an unknown question",
        )
    return rules


def _retrieve(state: ReviewState, fact: RetrievalRecorded) -> None:
    if fact.snapshot == UNBOUND:
        state.unbound_refs.update(fact.refs)
        return
    _require(set(fact.refs) <= state.units.keys(), ErrorCode.UNKNOWN_UNIT, fact, "retrieved ref")
    full, touched, unmapped = _cover(state, fact, fact.spans)
    state.retrieved.update(fact.refs, full, touched)
    state.unmapped_spans += unmapped


def _select(state: ReviewState, fact: SelectionRecorded) -> None:
    if fact.snapshot == UNBOUND:
        state.unbound_refs.update(fact.refs)
        return
    _require(set(fact.refs) <= state.units.keys(), ErrorCode.UNKNOWN_UNIT, fact, "selected ref")
    full, touched, unmapped = _cover(state, fact, fact.spans)
    state.selected.update(fact.refs, full, touched)
    state.unmapped_spans += unmapped


def _deliver(state: ReviewState, fact: DeliveryRecorded, policy: Policy) -> None:
    full, partial = set(fact.full), set(fact.partial)
    _require(fact.boundary == policy.boundary, ErrorCode.UNSUPPORTED_BOUNDARY, fact, fact.boundary)
    _require(not full & partial, ErrorCode.AMBIGUOUS_SPANS, fact, "unit both full and partial")
    if fact.snapshot == UNBOUND:  # observed, never citable
        state.unbound_refs.update(full | partial)
        return
    _require((full | partial) <= state.units.keys(), ErrorCode.UNKNOWN_UNIT, fact, "delivered ref")
    covered, touched, unmapped = _cover(state, fact, fact.spans)
    _require(
        not covered & partial,
        ErrorCode.AMBIGUOUS_SPANS,
        fact,
        "spans cover a unit the host reported as partial",
    )
    full |= covered
    partial = (partial | touched) - full
    state.unmapped_spans += unmapped
    if not fact.verified:  # a claim, not an observed handoff: kept, never credited (ARC-03)
        state.claimed.update(full | partial)
        return
    state.delivered.update(full)
    state.partially_delivered.update(partial)
    state.deliveries[fact.event_id] = frozenset(full)
    for unit in full:
        state.latest_full[unit] = fact.event_id


def _assess(state: ReviewState, fact: AssessmentRecorded, policy: Policy) -> list[Reopen]:
    question = state.questions.get(fact.question)
    if question is None:
        raise Rejected(ErrorCode.UNKNOWN_QUESTION, fact.event_id, fact.question)
    _require(not question.blockers, ErrorCode.BLOCKED, fact, f"{question.key} is blocked")
    _require(
        question.key not in state.held,
        ErrorCode.BLOCKED,
        fact,
        f"{question.key} is held for impact review",
    )
    _require(
        fact.assessment_id not in state.assessments,
        ErrorCode.DUPLICATE_ASSESSMENT,
        fact,
        f"{fact.assessment_id} already recorded",
    )
    if fact.disposition is Disposition.ABSENT:
        check_absence(state, question, fact)
    else:
        _require(fact.absence is None, ErrorCode.SCHEMA, fact, "only an absence has a certificate")
        cited = {c.unit for c in fact.evidence}
        _require(
            cited == set(question.requires), ErrorCode.INVALID_EVIDENCE, fact, "citations differ"
        )
    for citation in fact.evidence:
        _require(
            citation.unit in state.deliveries.get(citation.delivery, frozenset()),
            ErrorCode.INVALID_EVIDENCE,
            fact,
            f"{citation.unit} was not fully delivered by {citation.delivery}",
        )
    current_answers = set(state.current.values())
    for upstream in fact.upstream:
        _require(
            upstream in current_answers and state.assessments[upstream].question != question.key,
            ErrorCode.STALE_UPSTREAM,
            fact,
            f"{upstream} is not a current answer to another question",
        )
    current = state.current.get(question.key)
    competing = state.conflicts.get(question.key, ())
    if fact.supersedes is not None:
        _require(
            fact.supersedes == current or fact.supersedes in competing,
            ErrorCode.UNKNOWN_ASSESSMENT,
            fact,
            f"{fact.supersedes} is not a current answer to {question.key}",
        )
    examined = fact.absence.documents if fact.absence else ()
    state.assessments[fact.assessment_id] = AssessmentRecord(
        assessment_id=fact.assessment_id,
        question=question.key,
        seq=fact.seq,
        snapshot=fact.snapshot,
        evidence=fact.evidence,
        dependencies=edges(
            state, question, (c.delivery for c in fact.evidence), fact.upstream, examined
        ),
        actor=fact.actor,
        role=fact.role,
        conclusion=fact.conclusion,
        adverse=fact.adverse,
        model=fact.model,
        prompt=fact.prompt,
        evidence_policy=fact.evidence_policy,
        run_id=fact.run_id,
        disposition=str(fact.disposition),
        absence=fact.absence,
        cache=fact.cache,
    )
    for upstream in fact.upstream:
        state.downstream[upstream] = state.downstream.get(upstream, frozenset()) | {
            fact.assessment_id
        }
    return _settle(state, question.key, fact, current, competing, policy)


def _settle(
    state: ReviewState,
    key: str,
    fact: AssessmentRecorded,
    current: str | None,
    competing: tuple[str, ...],
    policy: Policy,
) -> list[Reopen]:
    """Decide what a new answer does to the question's current answer (EVD-04)."""
    new = fact.assessment_id
    if competing:  # already contested: every new answer joins until a reviewer adjudicates
        state.conflicts[key] = (*competing, new)
        return []
    state.reopened.pop(key, None)
    if current is None:
        state.current[key] = new
        return []
    if fact.supersedes == current:
        state.current[key] = new
        step = f"{key} re-answered: {current} superseded by {new}"
        _superseded(state, fact, key, current, new, SupersessionOutcome.SUPERSEDED, (step,))
        return _spread(state, [(current, (step,))], fact, policy)
    if equivalent(state.assessments[current], fact):
        state.current[key] = new  # agreement: dependents carry over to the newer answer
        step = f"{key} re-answered in agreement: {current} replaced by {new}"
        _superseded(state, fact, key, current, new, SupersessionOutcome.REPLACED, (step,))
        moved = state.downstream.pop(current, frozenset())
        state.downstream[new] = state.downstream.get(new, frozenset()) | moved
        return []
    del state.current[key]
    state.conflicts[key] = (current, new)
    step = f"{key} has competing answers {current} and {new}"
    _superseded(state, fact, key, current, new, SupersessionOutcome.CONFLICT, (step,))
    return _spread(state, [(current, (step,))], fact, policy)


def _spread(
    state: ReviewState,
    invalidated: list[tuple[str, tuple[str, ...]]],
    fact: Fact,
    policy: Policy,
) -> list[Reopen]:
    reopened, overflow = propagate(state, invalidated, fact, state.snapshot, policy.max_impact)
    if overflow:
        hold_for_review(state, fact)
    return reopened


def _adjudicate(state: ReviewState, fact: AdjudicationRecorded) -> None:
    competing = state.conflicts.get(fact.question)
    _require(competing is not None, ErrorCode.NO_CONFLICT, fact, f"{fact.question} has no conflict")
    assert competing is not None
    _require(
        fact.chosen in competing,
        ErrorCode.UNKNOWN_ASSESSMENT,
        fact,
        f"{fact.chosen} is not one of {', '.join(competing)}",
    )
    del state.conflicts[fact.question]
    state.current[fact.question] = fact.chosen
    state.adjudications[fact.question] = fact
    step = f"{fact.question} adjudicated: {fact.chosen} chosen"
    for prior in competing:
        if prior != fact.chosen:
            _superseded(
                state,
                fact,
                fact.question,
                prior,
                fact.chosen,
                SupersessionOutcome.ADJUDICATED,
                (step,),
            )


def _review_impact(state: ReviewState, fact: ImpactReviewed) -> list[Reopen]:
    """A reviewer places every answer held for one cause: kept answers count again, the rest
    reopen."""
    held = {key: h for key, h in state.held.items() if h.cause == fact.cause}
    _require(bool(held), ErrorCode.NO_IMPACT_HOLD, fact, f"nothing is held for {fact.cause}")
    placed = [*fact.keep, *fact.reopen]
    _require(
        len(placed) == len(set(placed)) and set(placed) == held.keys(),
        ErrorCode.INCOMPLETE_REVIEW,
        fact,
        f"place each of {', '.join(sorted(held))} exactly once",
    )
    for key in fact.keep:
        state.current[key] = held[key].assessment
        del state.held[key]
    reopened = []
    for key in fact.reopen:
        del state.held[key]
        reopen = Reopen(
            question=key,
            prior_assessment=held[key].assessment,
            codes=(ReopenCode.IMPACT_BOUND,),
            seq=fact.seq,
            from_snapshot=fact.snapshot,
            to_snapshot=fact.snapshot,
            removed_units=(),
            added_units=(),
            path=(
                f"the reach of {fact.cause} exceeded the policy bound",
                f"{key} reopened by impact review {fact.event_id}",
            ),
        )
        state.reopened[key] = reopen
        reopened.append(reopen)
    return reopened


def _derived_id(cause: str, kind: str, subject: str) -> str:
    """A derived fact's ID: deterministic from its cause, so replay derives the same one."""
    digest = hashlib.sha256(f"{cause}\x1f{kind}\x1f{subject}".encode()).hexdigest()
    return f"d-{digest[:40]}"


def _superseded(
    state: ReviewState,
    fact: Fact,
    question: str,
    prior: str,
    by: str,
    outcome: SupersessionOutcome,
    path: tuple[str, ...],
) -> None:
    event_id = _derived_id(fact.event_id, "superseded", prior)
    state.consequences[event_id] = AssessmentSuperseded(
        event_id=event_id,
        scope=fact.scope,
        snapshot=state.snapshot or UNBOUND,
        cause=fact.event_id,
        question=question,
        prior=prior,
        by=by,
        outcome=outcome,
        path=path,
    )


def _dependency_changed(state: ReviewState, fact: Fact, reopen: Reopen) -> None:
    """One derived fact per reopened answer. If a cause reopens a question twice, the last
    reopening, which is the one the state keeps, is recorded."""
    event_id = _derived_id(fact.event_id, "reopened", reopen.question)
    codes = tuple(str(code) for code in reopen.codes)
    path = reopen.path or (  # a direct change: the chain is the cause and the reopening
        f"{fact.event_id} moved {reopen.from_snapshot or 'nothing'} to {reopen.to_snapshot}",
        f"{reopen.question} reopened: {', '.join(codes)}",
    )
    state.consequences[event_id] = DependencyChanged(
        event_id=event_id,
        scope=fact.scope,
        snapshot=state.snapshot or UNBOUND,
        cause=fact.event_id,
        question=reopen.question,
        prior=reopen.prior_assessment,
        codes=codes,
        path=path,
        from_snapshot=reopen.from_snapshot,
        to_snapshot=reopen.to_snapshot,
        removed_units=reopen.removed_units,
        added_units=reopen.added_units,
    )


def _cover(
    state: ReviewState, fact: Fact, spans: tuple[Span, ...]
) -> tuple[set[str], set[str], int]:
    """Map one request's spans to units. Overlapping spans merge within this request only; a unit
    is full when the merged spans cover every byte of it and touched when they cover some. Also
    returns how many merged ranges touched no unit."""
    by_doc: dict[str, list[tuple[int, int]]] = {}
    for span in spans:
        doc = state.documents.get(span.document)
        _require(doc is not None, ErrorCode.UNKNOWN_DOCUMENT, fact, span.document)
        assert doc is not None
        _require(
            doc.rev == span.rev,
            ErrorCode.BAD_REVISION,
            fact,
            f"span targets {span.document}@{span.rev}; the snapshot has {doc.rev}",
        )
        _require(
            doc.length is not None and 0 <= span.start < span.end <= doc.length,
            ErrorCode.INVALID_SPAN,
            fact,
            f"[{span.start}, {span.end}) is outside {span.document} of length {doc.length}",
        )
        by_doc.setdefault(span.document, []).append((span.start, span.end))
    full: set[str] = set()
    touched: set[str] = set()
    unmapped = 0
    for doc_id, ranges in by_doc.items():
        merged = _merge(ranges)
        units = state.spanned_units.get(doc_id, ())
        unmapped += sum(1 for lo, hi in merged if not any(_overlap(lo, hi, u) for u in units))
        for unit in units:
            covered = sum(_overlap(lo, hi, unit) for lo, hi in merged)
            if covered == _size(unit):
                full.add(unit.ref)
            elif covered:
                touched.add(unit.ref)
    return full, touched, unmapped


def _merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for lo, hi in sorted(ranges):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _overlap(lo: int, hi: int, unit: Unit) -> int:
    assert unit.start is not None and unit.end is not None
    return max(0, min(hi, unit.end) - max(lo, unit.start))


def _size(unit: Unit) -> int:
    assert unit.start is not None and unit.end is not None
    return unit.end - unit.start


_KINDS: dict[type[Fact], str] = {
    ManifestPublished: "manifests",
    RetrievalRecorded: "retrievals",
    SelectionRecorded: "selections",
    CaptureDegraded: "capture_degraded",
    CaptureReconciled: "capture_reconciled",
    PlanRecorded: "plans",
    InventoryRefreshFailed: "inventory_refresh_failures",
    RunStarted: "runs_started",
    RunEnded: "runs_ended",
    DeliveryRecorded: "deliveries",
    AssessmentRecorded: "assessments",
    ManifestRevised: "manifests",
    AdjudicationRecorded: "adjudications",
    ImpactReviewed: "impact_reviews",
    CallStarted: "calls_started",
    CallEnded: "calls_ended",
}


def _index(
    items: Iterable[T], key: Callable[[T], str], code: ErrorCode, fact: Fact
) -> dict[str, T]:
    index: dict[str, T] = {}
    for item in items:
        k = key(item)
        _require(k not in index, code, fact, k)
        index[k] = item
    return index


def _require(condition: bool, code: ErrorCode, fact: Fact, detail: str) -> None:
    if not condition:
        raise Rejected(code, fact.event_id, detail)
