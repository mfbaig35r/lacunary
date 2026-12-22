"""Versioned engine checkpoints: `snapshot(state)` and `restore(checkpoint)` (RUS-01).

A checkpoint is canonical JSON of the logical state, bound to the policy revision it was built
under and protected by a digest of its body. Order is kept wherever behavior depends on it, such as
which delivery is the latest. Derived indexes are rebuilt from the manifest, not stored. A native
engine may use a different binary layout; it must restore to the same logical state.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any, TypeVar

from lacunary.domain import (
    Absence,
    AdjudicationRecorded,
    AssessmentRecord,
    CallStarted,
    CaptureDegraded,
    Citation,
    Dependency,
    DependencyKind,
    Fact,
    Held,
    InventoryRefreshFailed,
    PlanRecorded,
    Reopen,
    ReopenCode,
    RunStarted,
    Scope,
    Transition,
)
from lacunary.domain.codec import (
    canonical,
    decode_fact,
    decode_manifest,
    encode_fact,
    encode_manifest,
    encode_scope,
)
from lacunary.engine.policy import DEFAULT_POLICY, Policy
from lacunary.engine.state import ReviewState
from lacunary.engine.transitions import bind_membership

F = TypeVar("F", bound=Fact)

FORMAT = "lacunary-checkpoint/1"
ENGINE = "python/1"


class IncompatibleCheckpoint(ValueError):
    """The checkpoint cannot be trusted or does not fit this engine and policy. Replay instead."""


def snapshot(state: ReviewState, policy: Policy = DEFAULT_POLICY) -> bytes:
    body = _encode_state(state)
    envelope = {
        "format": FORMAT,
        "engine": ENGINE,
        "policy": policy.revision,
        "head": state.head,
        "digest": hashlib.sha256(canonical(body)).hexdigest(),
        "state": body,
    }
    return canonical(envelope)


def restore(checkpoint: bytes, policy: Policy = DEFAULT_POLICY) -> ReviewState:
    try:
        envelope = json.loads(checkpoint)
    except ValueError as exc:
        raise IncompatibleCheckpoint(f"unreadable checkpoint: {exc}") from exc
    if envelope.get("format") != FORMAT or envelope.get("engine") != ENGINE:
        raise IncompatibleCheckpoint(f"unsupported checkpoint {envelope.get('format')}")
    if envelope.get("policy") != policy.revision:
        raise IncompatibleCheckpoint(
            f"checkpoint built under {envelope.get('policy')}, not {policy.revision}"
        )
    body = envelope["state"]
    if hashlib.sha256(canonical(body)).hexdigest() != envelope["digest"]:
        raise IncompatibleCheckpoint("checkpoint digest does not match its body")
    state = _decode_state(body)
    if state.head != envelope["head"]:
        raise IncompatibleCheckpoint("checkpoint head does not match its state")
    return state


def _encode_state(s: ReviewState) -> dict[str, Any]:
    return {
        "scope": None if s.scope is None else encode_scope(s.scope),
        "head": s.head,
        "snapshot": s.snapshot,
        "seen": [encode_fact(f) for f in s.seen.values()],
        "manifest": None if s.manifest is None else encode_manifest(s.manifest),
        "unit_identity": [[ref, *identity] for ref, identity in s.unit_identity.items()],
        "retrieved": sorted(s.retrieved),
        "selected": sorted(s.selected),
        "delivered": sorted(s.delivered),
        "partially_delivered": sorted(s.partially_delivered),
        "deliveries": [[eid, sorted(units)] for eid, units in s.deliveries.items()],
        "assessments": [asdict(a) for a in s.assessments.values()],
        "current": [[key, aid] for key, aid in s.current.items()],
        "reopened": [asdict(r) for r in s.reopened.values()],
        "held": [[key, h.cause, h.assessment, h.seq] for key, h in s.held.items()],
        "downstream": [[aid, sorted(children)] for aid, children in s.downstream.items()],
        "transition": None if s.transition is None else asdict(s.transition),
        "activity": dict(s.activity),
        "unbound_refs": sorted(s.unbound_refs),
        "unmapped_spans": s.unmapped_spans,
        "started_calls": sorted(s.started_calls),
        "open_calls": [encode_fact(f) for f in s.open_calls.values()],
        "degraded": [encode_fact(f) for f in s.degraded.values()],
        "last_plan": None if s.last_plan is None else encode_fact(s.last_plan),
        "conflicts": [[key, list(ids)] for key, ids in s.conflicts.items()],
        "adjudications": [encode_fact(f) for f in s.adjudications.values()],
        "claimed": sorted(s.claimed),
        "stale_inventory": None if s.stale_inventory is None else encode_fact(s.stale_inventory),
        "open_runs": [encode_fact(f) for f in s.open_runs.values()],
    }


def _decode_state(b: Mapping[str, Any]) -> ReviewState:
    seen = [decode_fact(f) for f in b["seen"]]
    plan = b.get("last_plan")  # absent from checkpoints written before plans were recorded
    state = ReviewState(
        scope=None if b["scope"] is None else Scope(**b["scope"]),
        head=b["head"],
        snapshot=b["snapshot"],
        seen={f.event_id: f for f in seen},
        unit_identity={row[0]: (row[1], row[2], row[3], row[4]) for row in b["unit_identity"]},
        retrieved=set(b["retrieved"]),
        selected=set(b["selected"]),
        delivered=set(b["delivered"]),
        partially_delivered=set(b["partially_delivered"]),
        deliveries={eid: frozenset(units) for eid, units in b["deliveries"]},
        assessments={a["assessment_id"]: _assessment(a) for a in b["assessments"]},
        current={key: aid for key, aid in b["current"]},
        reopened={r["question"]: _reopen(r) for r in b["reopened"]},
        held={row[0]: Held(row[1], row[2], row[3]) for row in b.get("held", [])},
        downstream={aid: frozenset(children) for aid, children in b["downstream"]},
        transition=None if b["transition"] is None else _transition(b["transition"]),
        activity=dict(b["activity"]),
        unbound_refs=set(b["unbound_refs"]),
        unmapped_spans=b["unmapped_spans"],
        started_calls=set(b["started_calls"]),
        open_calls={f.call_id: f for f in _facts(b["open_calls"], CallStarted)},
        degraded={f.event_id: f for f in _facts(b["degraded"], CaptureDegraded)},
        last_plan=_facts([plan], PlanRecorded)[0] if plan else None,
        conflicts={key: tuple(ids) for key, ids in b.get("conflicts", [])},
        adjudications={
            f.question: f for f in _facts(b.get("adjudications", []), AdjudicationRecorded)
        },
        claimed=set(b.get("claimed", [])),
        open_runs={f.run_id: f for f in _facts(b.get("open_runs", []), RunStarted)},
        stale_inventory=(
            _facts([b["stale_inventory"]], InventoryRefreshFailed)[0]
            if b.get("stale_inventory")
            else None
        ),
    )
    for event_id, units in state.deliveries.items():  # engine-local index, rebuilt in order
        for unit in units:
            state.latest_full[unit] = event_id
    if b["manifest"] is not None:
        bind_membership(state, decode_manifest(b["manifest"]))
    return state


def _assessment(a: Mapping[str, Any]) -> AssessmentRecord:
    return AssessmentRecord(
        **{
            **a,
            "evidence": tuple(Citation(**c) for c in a["evidence"]),
            "dependencies": tuple(
                Dependency(DependencyKind(d["kind"]), d["target"]) for d in a["dependencies"]
            ),
            "absence": None
            if a.get("absence") is None
            else Absence(
                **{
                    **a["absence"],
                    "documents": tuple(a["absence"]["documents"]),
                    "exceptions": tuple(a["absence"]["exceptions"]),
                }
            ),
        }
    )


def _reopen(r: Mapping[str, Any]) -> Reopen:
    return Reopen(
        **{
            **r,
            "codes": tuple(ReopenCode(c) for c in r["codes"]),
            "removed_units": tuple(r["removed_units"]),
            "added_units": tuple(r["added_units"]),
            "path": tuple(r["path"]),
        }
    )


def _transition(t: Mapping[str, Any]) -> Transition:
    fields: dict[str, Any] = {k: tuple(v) if isinstance(v, list) else v for k, v in t.items()}
    return Transition(**fields)


def _facts(rows: list[Any], kind: type[F]) -> list[F]:
    facts = [decode_fact(row) for row in rows]
    typed = [f for f in facts if isinstance(f, kind)]
    if len(typed) != len(facts):
        raise IncompatibleCheckpoint(f"expected only {kind.__name__} records")
    return typed
