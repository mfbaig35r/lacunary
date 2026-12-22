"""Read-only views over a state: exact coverage, ranked gaps, the next action and explanations."""

from __future__ import annotations

from lacunary.domain import (
    Coverage,
    ErrorCode,
    Explanation,
    Gap,
    NextAction,
    Operation,
    Question,
    Ranked,
    Rejected,
    Reopen,
    Status,
    Summary,
)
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
        delivered=Coverage.of(unit_weights, state.delivered),
        analyzed=Coverage.of(unit_weights, analyzed),
        questions=Coverage.of(question_weights, set(state.current)),
        current=dict(state.current),
        stale=tuple(sorted(state.reopened)),
        statuses={key: status(state, q) for key, q in state.questions.items()},
        activity=dict(state.activity),
        unbound_refs=len(state.unbound_refs),
        open_calls=tuple(state.open_calls),
    )


def status(state: ReviewState, question: Question) -> Status:
    if question.blocked_by:
        return Status.BLOCKED
    if question.key in state.current:
        return Status.CURRENT
    if question.key in state.reopened:
        return Status.STALE
    if any(ref in state.delivered for ref in question.requires):
        return Status.PARTIAL
    return Status.UNTOUCHED


def rank(state: ReviewState) -> Ranked:
    """Open questions in default order: descending risk weight, descending count of required
    units without full delivery, then gap ID in UTF-8 byte order. Blocked work is a separate,
    equally ordered queue so it never drops out of view."""
    gaps = [_gap(state, q) for key, q in state.questions.items() if key not in state.current]
    gaps.sort(key=lambda g: (-g.weight, -len(g.missing_units), g.id.encode()))
    return Ranked(
        actionable=tuple(g for g in gaps if g.status is not Status.BLOCKED),
        blocked=tuple(g for g in gaps if g.status is Status.BLOCKED),
    )


def next_action(state: ReviewState) -> NextAction:
    ranked = rank(state)
    if state.snapshot is None:
        return NextAction(gap=None, stop_reason="NO_SNAPSHOT", blocked=())
    if ranked.actionable:
        return NextAction(gap=ranked.actionable[0], stop_reason=None, blocked=ranked.blocked)
    stop = "ONLY_BLOCKED_WORK" if ranked.blocked else "NO_OPEN_QUESTIONS"
    return NextAction(gap=None, stop_reason=stop, blocked=ranked.blocked)


def latest_delivery(state: ReviewState, unit: str) -> str | None:
    """The most recent delivery that carried `unit` in full, if any."""
    for event_id, full in reversed(state.deliveries.items()):
        if unit in full:
            return event_id
    return None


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
        blockers=question.blocked_by,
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
    if question.blocked_by:
        operation = Operation.REPAIR_SOURCE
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
        blockers=question.blocked_by,
        reopen=reopen,
        reason=_reason(state, question, operation, missing, reusable, reopen),
    )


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
    if operation is Operation.REPAIR_SOURCE:
        docs = ", ".join(f"{d} is {state.documents[d].state}" for d in question.blocked_by)
        parts.append(f"{question.key} is blocked: {docs}. Repair or replace the source.")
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
    if removed and added:
        return f"{removed} replaced by {added}"
    if removed:
        return f"no longer requires {removed}"
    if added:
        return f"now also requires {added}"
    return "the question definition changed"
