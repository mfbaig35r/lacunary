"""Views over a state: an authorized subset, run-only coverage and gap filters (SEC-02, MET-05,
GAP-04). Each returns new values; the state passed in is never changed."""

from __future__ import annotations

from dataclasses import replace

from lacunary.domain import Coverage, Gap, GapQuery, Question, RunView
from lacunary.engine.state import ReviewState
from lacunary.engine.transitions import bind_membership


def restrict(state: ReviewState, hidden: frozenset[str]) -> ReviewState:
    """The state as seen by someone who may not see `hidden` documents. Their units leave every
    population, and so does any question that would reveal them: one requiring a hidden unit,
    blocked by a hidden document, or about a family with a hidden member. Totals are recomputed
    for the authorized subset, never derived from the full ones."""
    if not hidden or state.manifest is None:
        return state
    m = state.manifest
    hidden_units = {u.ref for u in m.units if u.doc in hidden}
    hidden_families = {f.id for f in m.families if set(f.members) & hidden}

    def visible(q: Question) -> bool:
        return not (
            set(q.requires) & hidden_units
            or set(q.blocked_by) & hidden
            or q.subject in hidden_families
        )

    manifest = replace(
        m,
        documents=tuple(d for d in m.documents if d.id not in hidden),
        units=tuple(u for u in m.units if u.doc not in hidden),
        questions=tuple(q for q in m.questions if visible(q)),
        exclusions=tuple(x for x in m.exclusions if x.document not in hidden),
        expected=tuple(e for e in m.expected if e.id not in hidden),
        families=tuple(f for f in m.families if f.id not in hidden_families),
        rules=tuple(r for r in m.rules if r.document not in hidden),
    )
    view = state.copy()
    bind_membership(view, manifest)
    keep = set(view.questions)
    view.current = {k: a for k, a in view.current.items() if k in keep}
    view.reopened = {k: r for k, r in view.reopened.items() if k in keep}
    view.conflicts = {k: c for k, c in view.conflicts.items() if k in keep}
    view.adjudications = {k: a for k, a in view.adjudications.items() if k in keep}
    view.assessments = {a: r for a, r in view.assessments.items() if r.question in keep}
    for name in ("retrieved", "selected", "delivered", "partially_delivered", "claimed"):
        setattr(view, name, getattr(view, name) - hidden_units)
    view.deliveries = {e: units - hidden_units for e, units in view.deliveries.items()}
    view.latest_full = {u: e for u, e in view.latest_full.items() if u not in hidden_units}
    view.transition = None  # it could name hidden documents
    view.restricted = True
    return view


def run_view(state: ReviewState, run_id: str) -> RunView:
    completed = tuple(
        sorted(k for k, a in state.current.items() if state.assessments[a].run_id == run_id)
    )
    inherited = tuple(sorted(k for k in state.current if k not in completed))
    weights = {k: q.weight for k, q in state.questions.items()}
    return RunView(
        run_id=run_id,
        completed=Coverage.of(weights, set(completed)),
        completed_questions=completed,
        inherited=inherited,
    )


def matches(gap: Gap, query: GapQuery, state: ReviewState) -> bool:
    if query.categories and gap.category not in query.categories:
        return False
    if query.subjects and gap.subject not in query.subjects:
        return False
    if query.objectives and gap.objective not in query.objectives:
        return False
    if query.statuses and str(gap.status) not in query.statuses:
        return False
    if gap.weight < query.min_weight:
        return False
    if query.reopened_since and (gap.reopen is None or gap.reopen.seq < query.reopened_since):
        return False
    if query.actor is not None:
        prior = [gap.reopen.prior_assessment] if gap.reopen else []
        prior += list(state.conflicts.get(gap.question, ()))
        if not any(state.assessments[a].actor == query.actor for a in prior):
            return False
    return True


def filter_gaps(gaps: tuple[Gap, ...], query: GapQuery, state: ReviewState) -> tuple[Gap, ...]:
    return tuple(g for g in gaps if matches(g, query, state))
