"""Dependency tracking and invalidation (DEP-01, DEP-02).

When a snapshot changes, an answer reopens for any of three reasons, and every reopening records
the chain that caused it:

1. Its question's definition changed: required unit versions, subject, objective, blockers or
   applicability. Hosts express a reviewed amendment this way, by naming new unit versions.
2. Its subject is a declared family and a member changed. A reviewed dependency rule for the
   changed document narrows the reach to the questions it names; without one the reach is
   unknown, so every answer about the family reopens.
3. It relied on an answer that reopened, disappeared or was superseded. This follows the reverse
   index transitively with a visited set. Upstream answers must already be current when cited,
   so the graph cannot contain a cycle.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from lacunary.domain import (
    AssessmentRecord,
    Dependency,
    DependencyKind,
    DependencyRule,
    Document,
    Fact,
    Manifest,
    Question,
    Reopen,
    ReopenCode,
)
from lacunary.engine.state import ReviewState

Change = tuple[str, str]  # (family member, description)


def family_changes(old: Manifest | None, new: Manifest) -> dict[str, list[Change]]:
    """Per declared family, each member that changed between two snapshots."""
    if old is None:
        return {}
    before_docs = {d.id: d for d in old.documents}
    after_docs = {d.id: d for d in new.documents}
    before_members = {f.id: set(f.members) for f in old.families}
    changes: dict[str, list[Change]] = {}
    for family in new.families:
        before = before_members.get(family.id)
        after = set(family.members)
        found: list[Change] = []
        for member in sorted(after | (before or set())):
            if before is not None and member not in after:
                found.append((member, f"{member} left {family.id}"))
                continue
            if before is not None and member not in before:
                found.append((member, f"{member} joined {family.id}"))
                continue
            was, now = before_docs.get(member), after_docs.get(member)
            if was is None and now is not None:
                found.append((member, f"{member} was supplied"))
            elif was is not None and now is None:
                found.append((member, f"{member} is no longer supplied"))
            elif was is not None and now is not None and was.rev != now.rev:
                found.append((member, f"{member} revised {was.rev} to {now.rev}"))
            elif was is not None and now is not None and was.state != now.state:
                found.append((member, f"{member} is now {now.state}"))
        if found:
            changes[family.id] = found
    return changes


def direct_reasons(
    old: Question,
    new: Question,
    changes: dict[str, list[Change]],
    rules: dict[str, DependencyRule],
) -> tuple[tuple[ReopenCode, ...], tuple[str, ...]]:
    """Why a current answer to `old` no longer stands for `new`. Empty when it still stands."""
    codes: list[ReopenCode] = []
    path: list[str] = []
    if set(old.requires) != set(new.requires):
        codes.append(ReopenCode.DEPENDENCY_CHANGED)
    if (old.subject, old.objective) != (new.subject, new.objective):
        codes.append(ReopenCode.DEFINITION_CHANGED)
    if set(old.blockers) != set(new.blockers):
        codes.append(ReopenCode.NEWLY_BLOCKED)
    for member, description in changes.get(new.subject, ()):
        rule = rules.get(member)
        if rule is None:
            codes.append(ReopenCode.FAMILY_CHANGED)
            path.append(f"{description}, and no reviewed rule limits its reach")
        elif new.key in rule.affects:
            codes.append(ReopenCode.RULE_AFFECTED)
            path.append(f"{description}; the rule reviewed by {rule.reviewed_by} names {new.key}")
    return tuple(dict.fromkeys(codes)), tuple(path)


def propagate(
    state: ReviewState,
    invalidated: Iterable[tuple[str, tuple[str, ...]]],
    fact: Fact,
    prior_snapshot: str | None,
    limit: int,
) -> tuple[list[Reopen], bool]:
    """Reopen every current answer that relied, directly or transitively, on an invalidated one.
    Returns the reopenings and whether the traversal hit `limit`. A caller that sees True must
    treat the impact set as unbounded, never as the partial list (DEP-03)."""
    queue = deque(invalidated)
    visited = {assessment_id for assessment_id, _ in queue}
    reopened: list[Reopen] = []
    while queue:
        if len(visited) > limit:
            return reopened, True
        upstream, path = queue.popleft()
        for child in sorted(state.downstream.get(upstream, ())):
            if child in visited:
                continue
            visited.add(child)
            key = state.assessments[child].question
            if state.current.get(key) != child:
                continue
            del state.current[key]
            child_path = (*path, f"{key} relied on {upstream}")
            reopen = Reopen(
                question=key,
                prior_assessment=child,
                codes=(ReopenCode.UPSTREAM_CHANGED,),
                seq=fact.seq,
                from_snapshot=prior_snapshot,
                to_snapshot=fact.snapshot,
                removed_units=(),
                added_units=(),
                path=child_path,
            )
            state.reopened[key] = reopen
            reopened.append(reopen)
            queue.append((child, child_path))
    return reopened, False


def reopen_everything(state: ReviewState, fact: Fact, prior_snapshot: str | None) -> list[Reopen]:
    """The impact bound was reached: reopen every current answer for review rather than trust a
    truncated impact set."""
    reopened = []
    for key, assessment_id in list(state.current.items()):
        del state.current[key]
        reopen = Reopen(
            question=key,
            prior_assessment=assessment_id,
            codes=(ReopenCode.IMPACT_BOUND,),
            seq=fact.seq,
            from_snapshot=prior_snapshot,
            to_snapshot=fact.snapshot,
            removed_units=(),
            added_units=(),
            path=("the impact of this change exceeded the policy bound; review every answer",),
        )
        state.reopened[key] = reopen
        reopened.append(reopen)
    return reopened


def examined_changes(
    record: AssessmentRecord, before: dict[str, Document], after: dict[str, Document]
) -> list[str]:
    """For an absence answer, the examined documents that changed or disappeared."""
    if record.absence is None:
        return []
    found = []
    for doc_id in record.absence.documents:
        was, now = before.get(doc_id), after.get(doc_id)
        if now is None:
            found.append(f"examined {doc_id} is no longer supplied")
        elif was is not None and (was.rev, was.state) != (now.rev, now.state):
            found.append(f"examined {doc_id} changed to {now.rev} ({now.state})")
    return found


def edges(
    state: ReviewState,
    question: Question,
    deliveries: Iterable[str],
    upstream: Iterable[str],
    examined: Iterable[str] = (),
) -> tuple[Dependency, ...]:
    """Typed edges from a new assessment to everything it relies on, including family members
    that are expected but missing."""
    found = [Dependency(DependencyKind.UNIT, ref) for ref in question.requires]
    found += [Dependency(DependencyKind.DELIVERY, d) for d in dict.fromkeys(deliveries)]
    found += [
        Dependency(DependencyKind.OBJECTIVE, question.objective),
        Dependency(DependencyKind.SUBJECT, question.subject),
    ]
    families = state.manifest.families if state.manifest is not None else ()
    family = next((f for f in families if f.id == question.subject), None)
    for member in family.members if family else ():
        doc = state.documents.get(member)
        if doc is None:
            found.append(Dependency(DependencyKind.EXPECTED, member))
        else:
            found.append(Dependency(DependencyKind.DOCUMENT, f"{member}@{doc.rev}"))
    for doc_id in examined:
        found.append(Dependency(DependencyKind.DOCUMENT, f"{doc_id}@{state.documents[doc_id].rev}"))
    found += [Dependency(DependencyKind.ASSESSMENT, a) for a in upstream]
    return tuple(found)
