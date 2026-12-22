"""The one JSON shape of a fact, shared by storage, export and the interchange fixtures.

`canonical` gives stable bytes for digests: sorted keys, no whitespace, UTF-8. It is not yet the
RFC 8785 profile the shared service will need (RPL-02).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, fields
from typing import Any

from lacunary.domain.facts import (
    Absence,
    AdjudicationRecorded,
    AssessmentRecorded,
    AssessmentSuperseded,
    CallEnded,
    CallStarted,
    CallStatus,
    CaptureDegraded,
    CaptureReconciled,
    Citation,
    DeliveryRecorded,
    DependencyChanged,
    Disposition,
    Fact,
    ImpactReviewed,
    InventoryRefreshFailed,
    ManifestDelta,
    ManifestPublished,
    ManifestRevised,
    PlanRecorded,
    RetrievalRecorded,
    RunEnded,
    RunStarted,
    SelectionRecorded,
    SupersessionOutcome,
)
from lacunary.domain.model import (
    Applicability,
    Completeness,
    DependencyRule,
    Document,
    Exclusion,
    Expected,
    Family,
    Manifest,
    ParseState,
    Question,
    Scope,
    SourceCheck,
    Span,
    Unit,
)

INTERCHANGE_VERSION = "projection/1"
"""The reduced fixture format of the companion contract (CAT-02)."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def encode_scope(scope: Scope) -> dict[str, str]:
    return {"tenant": scope.tenant, "matter": scope.matter, "collection": scope.collection}


def encode_fact(fact: Fact) -> dict[str, Any]:
    event_type, payload = _payload(fact)
    return {
        "scope": encode_scope(fact.scope),
        "seq": fact.seq,
        "snapshot": fact.snapshot,
        "event_id": fact.event_id,
        "event_type": event_type,
        "payload": payload,
    }


def decode_fact(record: Mapping[str, Any]) -> Fact:
    header: dict[str, Any] = {
        "event_id": record["event_id"],
        "seq": record["seq"],
        "scope": Scope(**record["scope"]),
        "snapshot": record["snapshot"],
    }
    payload = record["payload"]
    match record["event_type"]:
        case "manifest.published":
            return ManifestPublished(**header, manifest=decode_manifest(payload))
        case "manifest.revised":
            return ManifestRevised(
                **header, base=payload["base"], delta=decode_delta(payload["delta"])
            )
        case "adjudication.recorded":
            return AdjudicationRecorded(
                **header,
                question=payload["question"],
                chosen=payload["chosen"],
                rationale=payload["rationale"],
                actor=payload["actor"],
            )
        case "retrieval.recorded":
            return RetrievalRecorded(
                **header,
                refs=tuple(payload["refs"]),
                spans=_decode_spans(payload),
                **_optional_in(payload, ("cache",)),
            )
        case "delivery.recorded":
            return DeliveryRecorded(
                **header,
                boundary=payload["boundary"],
                full=tuple(payload["full"]),
                partial=tuple(payload["partial"]),
                spans=_decode_spans(payload),
                **_optional_in(payload, ("verified",)),
            )
        case "selection.recorded":
            return SelectionRecorded(
                **header,
                refs=tuple(payload["refs"]),
                spans=_decode_spans(payload),
                **_optional_in(payload, ("stage", "cache")),
            )
        case "assessment.recorded":
            return AssessmentRecorded(
                **header,
                assessment_id=payload["assessment_id"],
                question=payload["question"],
                disposition=Disposition(payload["disposition"]),
                evidence=tuple(Citation(e["unit"], e["delivery"]) for e in payload["evidence"]),
                absence=_decode_absence(payload.get("absence")),
                **_optional_in(payload, _ASSESSMENT_OPTIONAL),
            )
        case "call.started":
            return CallStarted(
                **header,
                call_id=payload["call_id"],
                operation=payload["operation"],
                target=payload["target"],
                **_optional_in(payload, _CALL_STARTED_OPTIONAL),
            )
        case "call.ended":
            return CallEnded(
                **header,
                call_id=payload["call_id"],
                status=CallStatus(payload["status"]),
                **_optional_in(payload, _CALL_ENDED_OPTIONAL),
            )
        case "plan.recorded":
            return PlanRecorded(
                **header,
                started_seq=payload["started_seq"],
                policy=payload["policy"],
                gaps=tuple(payload["gaps"]),
                steps=payload["steps"],
                stop_reason=payload["stop_reason"],
            )
        case "run.started":
            return RunStarted(
                **header,
                run_id=payload["run_id"],
                actor=payload["actor"],
                role=payload["role"],
                config_digest=payload["config_digest"],
                versions_digest=payload["versions_digest"],
            )
        case "impact.reviewed":
            return ImpactReviewed(
                **header,
                cause=payload["cause"],
                keep=tuple(payload["keep"]),
                reopen=tuple(payload["reopen"]),
                rationale=payload["rationale"],
                actor=payload.get("actor"),
            )
        case "assessment.superseded":
            return AssessmentSuperseded(
                **header,
                cause=payload["cause"],
                question=payload["question"],
                prior=payload["prior"],
                by=payload["by"],
                outcome=SupersessionOutcome(payload["outcome"]),
                path=tuple(payload["path"]),
            )
        case "dependency.changed":
            return DependencyChanged(
                **header,
                cause=payload["cause"],
                question=payload["question"],
                prior=payload["prior"],
                codes=tuple(payload["codes"]),
                path=tuple(payload["path"]),
                from_snapshot=payload.get("from_snapshot"),
                to_snapshot=payload["to_snapshot"],
                **_optional_in(payload, ("removed_units", "added_units")),
            )
        case "run.ended":
            return RunEnded(
                **header,
                run_id=payload["run_id"],
                status=payload["status"],
                pending=payload.get("pending", 0),
            )
        case "inventory.refresh_failed":
            return InventoryRefreshFailed(
                **header, watermark=payload.get("watermark"), reason=payload["reason"]
            )
        case "capture.degraded":
            return CaptureDegraded(
                **header, reason=payload["reason"], **_optional_in(payload, ("missing",))
            )
        case "capture.reconciled":
            return CaptureReconciled(
                **header,
                degraded=payload["degraded"],
                outcome=payload["outcome"],
                proof=payload["proof"],
            )
        case other:
            raise ValueError(f"unknown event type {other}")


def _payload(fact: Fact) -> tuple[str, dict[str, Any]]:
    match fact:
        case ManifestPublished(manifest=m):
            return "manifest.published", encode_manifest(m)
        case ManifestRevised():
            return "manifest.revised", {"base": fact.base, "delta": encode_delta(fact.delta)}
        case AdjudicationRecorded():
            return "adjudication.recorded", {
                "question": fact.question,
                "chosen": fact.chosen,
                "rationale": fact.rationale,
                "actor": fact.actor,
            }
        case RetrievalRecorded():
            return (
                "retrieval.recorded",
                {"refs": list(fact.refs)} | _encode_spans(fact.spans) | _optional(fact, ("cache",)),
            )
        case DeliveryRecorded():
            return "delivery.recorded", {
                "boundary": fact.boundary,
                "ack": True,
                "full": list(fact.full),
                "partial": list(fact.partial),
            } | _encode_spans(fact.spans) | _optional(fact, ("verified",))
        case SelectionRecorded():
            return "selection.recorded", {"refs": list(fact.refs)} | _encode_spans(
                fact.spans
            ) | _optional(fact, ("stage", "cache"))
        case AssessmentRecorded():
            return "assessment.recorded", {
                "assessment_id": fact.assessment_id,
                "question": fact.question,
                "disposition": str(fact.disposition),
                "evidence": [{"unit": c.unit, "delivery": c.delivery} for c in fact.evidence],
            } | _optional(fact, _ASSESSMENT_OPTIONAL) | _encode_absence(fact.absence)
        case CallStarted():
            return "call.started", {
                "call_id": fact.call_id,
                "operation": fact.operation,
                "target": fact.target,
            } | _optional(fact, _CALL_STARTED_OPTIONAL)
        case CallEnded():
            return "call.ended", {
                "call_id": fact.call_id,
                "status": str(fact.status),
            } | _optional(fact, _CALL_ENDED_OPTIONAL)
        case PlanRecorded():
            return "plan.recorded", {
                "started_seq": fact.started_seq,
                "policy": fact.policy,
                "gaps": list(fact.gaps),
                "steps": fact.steps,
                "stop_reason": fact.stop_reason,
            }
        case RunStarted():
            return "run.started", {
                "run_id": fact.run_id,
                "actor": fact.actor,
                "role": fact.role,
                "config_digest": fact.config_digest,
                "versions_digest": fact.versions_digest,
            }
        case ImpactReviewed():
            reviewed: dict[str, Any] = {
                "cause": fact.cause,
                "keep": list(fact.keep),
                "reopen": list(fact.reopen),
                "rationale": fact.rationale,
            }
            if fact.actor is not None:
                reviewed["actor"] = fact.actor
            return "impact.reviewed", reviewed
        case AssessmentSuperseded():
            return "assessment.superseded", {
                "cause": fact.cause,
                "question": fact.question,
                "prior": fact.prior,
                "by": fact.by,
                "outcome": str(fact.outcome),
                "path": list(fact.path),
            }
        case DependencyChanged():
            changed: dict[str, Any] = {
                "cause": fact.cause,
                "question": fact.question,
                "prior": fact.prior,
                "codes": list(fact.codes),
                "path": list(fact.path),
                "to_snapshot": fact.to_snapshot,
            }
            if fact.from_snapshot is not None:
                changed["from_snapshot"] = fact.from_snapshot
            return "dependency.changed", changed | _optional(fact, ("removed_units", "added_units"))
        case RunEnded():
            return "run.ended", {"run_id": fact.run_id, "status": fact.status} | _optional(
                fact, ("pending",)
            )
        case InventoryRefreshFailed():
            return "inventory.refresh_failed", _drop_empty(
                {"watermark": fact.watermark, "reason": fact.reason}
            )
        case CaptureDegraded():
            return "capture.degraded", {"reason": fact.reason} | _optional(fact, ("missing",))
        case CaptureReconciled():
            return "capture.reconciled", {
                "degraded": fact.degraded,
                "outcome": fact.outcome,
                "proof": fact.proof,
            }
    raise TypeError(f"unsupported fact type {type(fact).__name__}")


def encode_manifest(m: Manifest) -> dict[str, Any]:
    """Optional fields are written only when they differ from their defaults, so a manifest in
    the projection/1 fixture shape encodes to exactly that shape."""
    payload: dict[str, Any] = {
        "documents": [_encode_document(d) for d in m.documents],
        "units": [_drop_empty(_shallow(u)) for u in m.units],
        "questions": [_encode_question(q) for q in m.questions],
    }
    if m.completeness is not Completeness.COMPLETE:
        payload["completeness"] = str(m.completeness)
    optional = {
        "watermark": m.watermark,
        "exclusions": _encode_exclusions(m.exclusions),
        "expected": [asdict(x) for x in m.expected],
        "unenumerated": list(m.unenumerated),
        "families": _encode_families(m.families),
        "rules": _encode_rules(m.rules),
        "checks": _encode_checks(m.checks),
    }
    return payload | _drop_empty(optional)


def decode_manifest(payload: Mapping[str, Any]) -> Manifest:
    """A manifest without `completeness` is complete: the projection/1 contract defines each
    fixture manifest as complete normalized membership. Hosts with a partial or unknown
    enumeration must say so."""
    return Manifest(
        documents=tuple(_decode_document(d) for d in payload["documents"]),
        units=tuple(Unit(**_weighted(u)) for u in payload["units"]),
        questions=tuple(_decode_question(q) for q in payload["questions"]),
        completeness=Completeness(payload.get("completeness", "complete")),
        watermark=payload.get("watermark"),
        exclusions=_decode_exclusions(payload.get("exclusions", ())),
        expected=tuple(Expected(**x) for x in payload.get("expected", ())),
        unenumerated=tuple(payload.get("unenumerated", ())),
        families=_decode_families(payload.get("families", ())),
        rules=_decode_rules(payload.get("rules", ())),
        checks=_decode_checks(payload.get("checks", ())),
    )


def encode_delta(d: ManifestDelta) -> dict[str, Any]:
    out: dict[str, Any] = {
        "remove_documents": list(d.remove_documents),
        "upsert_documents": [_encode_document(x) for x in d.upsert_documents],
        "remove_units": list(d.remove_units),
        "upsert_units": [_drop_empty(asdict(u)) for u in d.upsert_units],
        "remove_questions": list(d.remove_questions),
        "upsert_questions": [_encode_question(q) for q in d.upsert_questions],
    }
    out = {k: v for k, v in out.items() if v}
    replaced: dict[str, Any] = {
        "completeness": None if d.completeness is None else str(d.completeness),
        "watermark": d.watermark,
        "exclusions": None if d.exclusions is None else _encode_exclusions(d.exclusions),
        "expected": None if d.expected is None else [asdict(x) for x in d.expected],
        "unenumerated": None if d.unenumerated is None else list(d.unenumerated),
        "families": None if d.families is None else _encode_families(d.families),
        "rules": None if d.rules is None else _encode_rules(d.rules),
        "checks": None if d.checks is None else _encode_checks(d.checks),
    }
    return out | {k: v for k, v in replaced.items() if v is not None}


def decode_delta(p: Mapping[str, Any]) -> ManifestDelta:
    def maybe(key: str, decode: Any) -> Any:
        return decode(p[key]) if key in p else None

    return ManifestDelta(
        remove_documents=tuple(p.get("remove_documents", ())),
        upsert_documents=tuple(_decode_document(d) for d in p.get("upsert_documents", ())),
        remove_units=tuple(p.get("remove_units", ())),
        upsert_units=tuple(Unit(**_weighted(u)) for u in p.get("upsert_units", ())),
        remove_questions=tuple(p.get("remove_questions", ())),
        upsert_questions=tuple(_decode_question(q) for q in p.get("upsert_questions", ())),
        completeness=maybe("completeness", Completeness),
        watermark=p.get("watermark"),
        exclusions=maybe("exclusions", _decode_exclusions),
        expected=maybe("expected", lambda xs: tuple(Expected(**x) for x in xs)),
        unenumerated=maybe("unenumerated", tuple),
        families=maybe("families", _decode_families),
        rules=maybe("rules", _decode_rules),
        checks=maybe("checks", _decode_checks),
    )


def _encode_document(d: Document) -> dict[str, Any]:
    return _drop_empty({**_shallow(d), "state": str(d.state), "unmapped": list(d.unmapped)})


def _decode_document(d: Mapping[str, Any]) -> Document:
    return Document(
        **{**d, "state": ParseState(d["state"]), "unmapped": tuple(d.get("unmapped", ()))}
    )


def _decode_question(q: Mapping[str, Any]) -> Question:
    return Question(
        key=q["id"],
        subject=q["subject"],
        objective=q["objective"],
        requires=tuple(q["requires"]),
        blocked_by=tuple(q["blocked_by"]),
        **{k: v for k, v in _weighted(q).items() if k in ("weight", "weight_basis")},
        category=q.get("category"),
        applicability=Applicability(q.get("applicability", "applicable")),
        applicability_reason=q.get("applicability_reason"),
    )


def _encode_exclusions(xs: tuple[Exclusion, ...]) -> list[dict[str, Any]]:
    return [_drop_empty(asdict(x)) for x in xs]


def _decode_exclusions(xs: Any) -> tuple[Exclusion, ...]:
    return tuple(Exclusion(**x) for x in xs)


def _encode_families(fs: tuple[Family, ...]) -> list[dict[str, Any]]:
    return [{"id": f.id, "members": list(f.members)} for f in fs]


def _decode_families(fs: Any) -> tuple[Family, ...]:
    return tuple(Family(f["id"], tuple(f["members"])) for f in fs)


def _encode_rules(rs: tuple[DependencyRule, ...]) -> list[dict[str, Any]]:
    return [
        {"document": r.document, "affects": list(r.affects), "reviewed_by": r.reviewed_by}
        for r in rs
    ]


def _decode_rules(rs: Any) -> tuple[DependencyRule, ...]:
    return tuple(DependencyRule(r["document"], tuple(r["affects"]), r["reviewed_by"]) for r in rs)


def _encode_checks(cs: tuple[SourceCheck, ...]) -> list[dict[str, Any]]:
    return [_drop_empty(asdict(c)) | {"passed": c.passed, "sample": c.sample} for c in cs]


def _decode_checks(cs: Any) -> tuple[SourceCheck, ...]:
    return tuple(SourceCheck(**c) for c in cs)


def _encode_question(q: Question) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": q.key,
        "subject": q.subject,
        "objective": q.objective,
        "requires": list(q.requires),
        "blocked_by": list(q.blocked_by),
        "weight": q.weight,
    }
    if q.weight_basis is not None:
        row["weight_basis"] = q.weight_basis
    if q.category is not None:
        row["category"] = q.category
    if q.applicability is not Applicability.APPLICABLE:
        row["applicability"] = str(q.applicability)
    if q.applicability_reason is not None:
        row["applicability_reason"] = q.applicability_reason
    return row


_ASSESSMENT_OPTIONAL = (
    "upstream",
    "actor",
    "role",
    "evidence_policy",
    "conclusion",
    "adverse",
    "model",
    "prompt",
    "run_id",
    "supersedes",
    "cache",
)
_CALL_STARTED_OPTIONAL = ("parent", "logical", "root", "attempt", "parameters", "model")
_CALL_ENDED_OPTIONAL = ("error_class", "returned", "truncated", "cache")


def _encode_absence(absence: Absence | None) -> dict[str, Any]:
    if absence is None:
        return {}
    return {"absence": _drop_empty(asdict(absence)) | {"documents": list(absence.documents)}}


def _decode_absence(raw: Any) -> Absence | None:
    if raw is None:
        return None
    return Absence(
        expected=raw["expected"],
        rule=raw["rule"],
        documents=tuple(raw["documents"]),
        exceptions=tuple(raw.get("exceptions", ())),
    )


def _optional(fact: Fact, names: tuple[str, ...]) -> dict[str, Any]:
    """Fields that differ from their defaults, so older records and fixtures keep their shape."""
    defaults = {f.name: f.default for f in fields(fact)}
    out: dict[str, Any] = {}
    for name in names:
        value = getattr(fact, name)
        if value != defaults[name]:
            out[name] = list(value) if isinstance(value, tuple) else value
    return out


def _optional_in(payload: Mapping[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    return {
        name: tuple(payload[name]) if isinstance(payload[name], list) else payload[name]
        for name in names
        if name in payload
    }


def _encode_spans(spans: tuple[Span, ...]) -> dict[str, Any]:
    return {"spans": [asdict(s) for s in spans]} if spans else {}


def _decode_spans(payload: Mapping[str, Any]) -> tuple[Span, ...]:
    return tuple(Span(**s) for s in payload.get("spans", ()))


def _weighted(row: Mapping[str, Any]) -> dict[str, Any]:
    """An unspecified weight resolves to one, marked as a default rather than a decision."""
    if "weight" in row:
        return dict(row)
    return {**row, "weight": 1, "weight_basis": "default"}


_NAMES: dict[type, tuple[str, ...]] = {}


def _shallow(value: Any) -> dict[str, Any]:
    """`asdict` for a flat dataclass, without its recursive deep copy: inventories hold hundreds
    of thousands of units, and copying each one dominated encoding a manifest."""
    kind = type(value)
    names = _NAMES.get(kind)
    if names is None:
        names = _NAMES[kind] = tuple(f.name for f in fields(value))
    return {name: getattr(value, name) for name in names}


def _drop_empty(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if v not in (None, [], ())}
