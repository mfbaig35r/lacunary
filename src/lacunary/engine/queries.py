"""Read-only views over a state: exact coverage, ranked gaps, the next action and explanations."""

from __future__ import annotations

import heapq
from dataclasses import replace

from lacunary.domain import (
    APPLICABILITY_BLOCKER,
    Applicability,
    Completeness,
    Coverage,
    ErrorCode,
    Explanation,
    Gap,
    Inventory,
    NextAction,
    ObjectiveCoverage,
    Operation,
    ParseState,
    Question,
    Ranked,
    Rejected,
    Reopen,
    Status,
    Summary,
)
from lacunary.engine.ranking import Ranker
from lacunary.engine.state import ReviewState


def summarize(state: ReviewState) -> Summary:
    unit_weights = {ref: unit.weight for ref, unit in state.units.items()}
    question_weights = {key: q.weight for key, q in state.questions.items()}
    analyzed = {ref for key in state.current for ref in state.questions[key].requires}
    return Summary(
        scope=state.scope,
        seq=state.head,
        snapshot=state.snapshot,
        retrieved=Coverage.of(unit_weights, state.retrieved),
        selected=Coverage.of(unit_weights, state.selected),
        delivered=Coverage.of(unit_weights, state.delivered),
        analyzed=Coverage.of(unit_weights, analyzed),
        questions=Coverage.of(question_weights, set(state.current)),
        current=dict(state.current),
        stale=tuple(sorted(state.reopened)),
        statuses={key: status(state, q) for key, q in state.questions.items()},
        activity=dict(state.activity),
        unbound_refs=len(state.unbound_refs),
        open_calls=tuple(state.open_calls),
        inventory=inventory(state),
        unmapped_spans=state.unmapped_spans,
        transition=state.transition,
        degraded=tuple(state.degraded),
        conflicts={k: v for k, v in state.conflicts.items()},
        claimed=len(state.claimed),
        adverse=tuple(sorted(k for k, a in state.current.items() if state.assessments[a].adverse)),
    )


def objective_coverage(state: ReviewState) -> dict[str, ObjectiveCoverage]:
    """Coverage per objective over the units its eligible questions require (MET-02)."""
    by_objective: dict[str, list[Question]] = {}
    for question in state.questions.values():
        by_objective.setdefault(question.objective, []).append(question)
    stock = inventory(state)
    complete_inventory = stock is not None and stock.completeness is Completeness.COMPLETE
    analyzed = {r for k in state.current for r in state.questions[k].requires}
    result: dict[str, ObjectiveCoverage] = {}
    for objective, questions in sorted(by_objective.items()):
        refs = tuple(dict.fromkeys(r for q in questions for r in q.requires))
        weights = {r: state.units[r].weight for r in refs}
        blocked = [q.key for q in questions if q.blockers]
        mapping = "units required by the objective's eligible questions"
        if not complete_inventory:
            mapping += "; inventory enumeration is not complete"
        if blocked:
            mapping += f"; blocked questions may need more: {', '.join(blocked)}"
        result[objective] = ObjectiveCoverage(
            objective=objective,
            units=refs,
            retrieved=Coverage.of(weights, state.retrieved),
            selected=Coverage.of(weights, state.selected),
            delivered=Coverage.of(weights, state.delivered),
            analyzed=Coverage.of(weights, analyzed),
            questions=Coverage.of({q.key: q.weight for q in questions}, set(state.current)),
            mapping=mapping,
            mapping_complete=complete_inventory and not blocked,
        )
    return result


def inventory(state: ReviewState) -> Inventory | None:
    """How the active snapshot's denominator was formed, and what it leaves out."""
    m = state.manifest
    if m is None:
        return None
    excluded = {x.document for x in m.exclusions}
    return Inventory(
        completeness=m.completeness,
        watermark=m.watermark,
        documents={
            str(s): sum(1 for d in m.documents if d.state is s and d.id not in excluded)
            for s in ParseState
        },
        partial_regions={d.id: d.unmapped for d in m.documents if d.state is ParseState.PARTIAL},
        excluded=m.exclusions,
        excluded_weight=sum(x.weight for x in m.exclusions if x.weight is not None),
        excluded_weight_unknown=sum(1 for x in m.exclusions if x.weight is None),
        expected_missing=m.expected,
        inapplicable={q.key: q.applicability_reason for q in m.questions if not q.eligible},
        undecided=tuple(q.key for q in m.questions if q.applicability is Applicability.UNKNOWN),
        unenumerated=m.unenumerated,
    )


IMPACT_REVIEW = "impact-review:"
"""Prefix of the blocker on a question whose answer is held for impact review."""


def blockers(state: ReviewState, question: Question) -> tuple[str, ...]:
    """What blocks a question: its manifest blockers, and an impact review if its answer is
    held."""
    held = state.held.get(question.key)
    return question.blockers if held is None else (*question.blockers, IMPACT_REVIEW + held.cause)


def status(state: ReviewState, question: Question) -> Status:
    if question.blockers or question.key in state.held:
        return Status.BLOCKED
    if question.key in state.conflicts:
        return Status.CONFLICT
    if question.key in state.current:
        return Status.CURRENT
    if question.key in state.reopened:
        return Status.STALE
    if any(ref in state.delivered for ref in question.requires):
        return Status.PARTIAL
    return Status.UNTOUCHED


def rank(state: ReviewState, ranker: Ranker | None = None, limit: int | None = None) -> Ranked:
    """Open questions in default order: descending risk weight, descending count of required
    units without full delivery, then gap ID in UTF-8 byte order. Blocked work is a separate,
    equally ordered queue so it never drops out of view. With a ranker, each gap carries its
    score and the order is by score, then gap ID. `limit` caps the actionable queue; the order
    is the same as without it, but only the gaps returned are built."""
    open_questions = [q for key, q in state.questions.items() if key not in state.current]
    if ranker is None and limit is not None:
        delivered = state.delivered
        blocked = [q for q in open_questions if q.blockers or q.key in state.held]
        actionable = [q for q in open_questions if not (q.blockers or q.key in state.held)]
        top = heapq.nsmallest(
            limit,
            actionable,
            key=lambda q: (
                -q.weight,
                -sum(1 for ref in q.requires if ref not in delivered),
                q.key.encode(),
            ),
        )
        return Ranked(
            actionable=tuple(_gap(state, q) for q in top),
            blocked=tuple(_ordered([_gap(state, q) for q in blocked])),
        )
    gaps = [_gap(state, q) for q in open_questions]
    gaps.sort(key=lambda g: (-g.weight, -len(g.missing_units), g.id.encode()))
    if ranker is not None:
        gaps = [replace(g, score=ranker.score(g, state)) for g in gaps]
        gaps.sort(key=lambda g: (-g.score.value if g.score else 0.0, g.id.encode()))
    return Ranked(
        actionable=tuple(g for g in gaps if g.status is not Status.BLOCKED),
        blocked=tuple(g for g in gaps if g.status is Status.BLOCKED),
    )


def _ordered(gaps: list[Gap]) -> list[Gap]:
    return sorted(gaps, key=lambda g: (-g.weight, -len(g.missing_units), g.id.encode()))


def next_action(state: ReviewState) -> NextAction:
    ranked = rank(state, limit=1)
    if state.snapshot is None:
        return NextAction(gap=None, stop_reason="NO_SNAPSHOT", blocked=())
    if ranked.actionable:
        return NextAction(gap=ranked.actionable[0], stop_reason=None, blocked=ranked.blocked)
    stop = "ONLY_BLOCKED_WORK" if ranked.blocked else "NO_OPEN_QUESTIONS"
    return NextAction(gap=None, stop_reason=stop, blocked=ranked.blocked)


def latest_delivery(state: ReviewState, unit: str) -> str | None:
    """The most recent delivery that carried `unit` in full, if any."""
    return state.latest_full.get(unit)


def explain(state: ReviewState, key: str) -> Explanation:
    question = state.questions.get(key)
    if question is None:
        raise Rejected(ErrorCode.UNKNOWN_QUESTION, None, key)
    current_id = state.current.get(key)
    return Explanation(
        question=key,
        status=status(state, question),
        requires=question.requires,
        delivered=tuple(ref for ref in question.requires if ref in state.delivered),
        blockers=blockers(state, question),
        current=state.assessments[current_id] if current_id else None,
        history=tuple(
            sorted(
                (a for a in state.assessments.values() if a.question == key),
                key=lambda a: a.seq,
            )
        ),
        reopen=state.reopened.get(key),
    )


def _gap(state: ReviewState, question: Question) -> Gap:
    missing = tuple(ref for ref in question.requires if ref not in state.delivered)
    reusable = tuple(ref for ref in question.requires if ref in state.delivered)
    blocked_by = blockers(state, question)
    if question.key in state.held:
        operation = Operation.REVIEW_IMPACT
    elif question.blockers:
        operation = _blocking_operation(state, question)
    elif question.key in state.conflicts:
        operation = Operation.ADJUDICATE
    elif missing:
        operation = Operation.DELIVER_UNITS
    else:
        operation = Operation.ASSESS
    reopen = state.reopened.get(question.key)
    assert state.snapshot is not None
    return Gap(
        id=question.key,
        snapshot=state.snapshot,
        seq=state.head,
        question=question.key,
        subject=question.subject,
        objective=question.objective,
        status=status(state, question),
        weight=question.weight,
        operation=operation,
        missing_units=missing,
        reusable_units=reusable,
        blockers=blocked_by,
        reopen=reopen,
        reason=_reason(state, question, operation, missing, reusable, reopen),
        category=question.category,
        urgency="blocked"
        if blocked_by
        else "conflict"
        if question.key in state.conflicts
        else "reopened"
        if reopen
        else "open",
        estimated_work=None
        if blocked_by
        else 1
        if question.key in state.conflicts
        else (1 if missing else 0) + 1,
    )


def _blocking_operation(state: ReviewState, question: Question) -> Operation:
    if APPLICABILITY_BLOCKER in question.blockers:
        return Operation.RESOLVE_APPLICABILITY
    if any(b not in state.documents for b in question.blocked_by):
        return Operation.OBTAIN_MISSING
    return Operation.REPAIR_SOURCE


def _describe_blocker(state: ReviewState, question: Question, blocker: str) -> str:
    if blocker.startswith(IMPACT_REVIEW):
        held = state.held[question.key]
        return (
            f"its answer {held.assessment} is held because the reach of "
            f"{blocker.removeprefix(IMPACT_REVIEW)} exceeded the policy bound"
        )
    if blocker == APPLICABILITY_BLOCKER:
        return f"its applicability is undecided ({question.applicability_reason})"
    doc = state.documents.get(blocker)
    if doc is None:
        assert state.manifest is not None
        found = next((e for e in state.manifest.expected if e.id == blocker), None)
        detail = f" ({found.description})" if found else ""
        return f"{blocker} is expected but missing{detail}"
    if doc.state is ParseState.PARTIAL:
        return f"{blocker} is partially parsed (unmapped: {', '.join(doc.unmapped) or 'unknown'})"
    if doc.state is ParseState.UNPARSED:
        return f"{blocker} is unparsed"
    return f"{blocker} is unavailable"


_BLOCKED_NEXT = {
    Operation.REVIEW_IMPACT: "A reviewer must keep or reopen each held answer.",
    Operation.RESOLVE_APPLICABILITY: "Decide whether the question applies.",
    Operation.OBTAIN_MISSING: "Obtain the missing document.",
    Operation.REPAIR_SOURCE: "Repair or replace the source.",
}


def _reason(
    state: ReviewState,
    question: Question,
    operation: Operation,
    missing: tuple[str, ...],
    reusable: tuple[str, ...],
    reopen: Reopen | None,
) -> str:
    """A human-readable reason rebuilt only from recorded inputs."""
    parts: list[str] = []
    if reopen is not None:
        parts.append(
            f"{question.key} reopened at seq {reopen.seq} ({reopen.from_snapshot} to "
            f"{reopen.to_snapshot}): {_change(reopen)}."
        )
    if operation is Operation.ADJUDICATE:
        competing = ", ".join(state.conflicts[question.key])
        parts.append(
            f"{question.key} has competing answers ({competing}). Record an adjudication with a "
            "rationale, or supersede one explicitly."
        )
    elif operation in _BLOCKED_NEXT:
        why = "; ".join(_describe_blocker(state, question, b) for b in blockers(state, question))
        parts.append(f"{question.key} is blocked: {why}. {_BLOCKED_NEXT[operation]}")
    elif operation is Operation.DELIVER_UNITS:
        parts.append(f"Deliver {', '.join(missing)} in full.")
        if reusable:
            verb = "remains" if len(reusable) == 1 else "remain"
            parts.append(f"{', '.join(reusable)} {verb} valid evidence.")
    else:
        cited = ", ".join(question.requires) or "the required scope"
        parts.append(f"Evidence is complete. Assess {question.key} citing {cited}.")
    return " ".join(parts)


def _change(reopen: Reopen) -> str:
    removed, added = ", ".join(reopen.removed_units), ", ".join(reopen.added_units)
    parts = []
    if removed and added:
        parts.append(f"{removed} replaced by {added}")
    elif removed:
        parts.append(f"no longer requires {removed}")
    elif added:
        parts.append(f"now also requires {added}")
    parts += reopen.path
    return "; ".join(parts) or "the question definition changed"
