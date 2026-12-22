"""The one JSON shape of a fact, shared by storage, export and the interchange fixtures.

`canonical` gives stable bytes for digests: sorted keys, no whitespace, UTF-8. It is not yet the
RFC 8785 profile the shared service will need (RPL-02).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from lacunary.domain.facts import (
    AssessmentRecorded,
    CallEnded,
    CallStarted,
    CallStatus,
    Citation,
    DeliveryRecorded,
    Disposition,
    Fact,
    ManifestPublished,
    RetrievalRecorded,
)
from lacunary.domain.model import Document, Manifest, ParseState, Question, Scope, Unit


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
        case "retrieval.recorded":
            return RetrievalRecorded(**header, refs=tuple(payload["refs"]))
        case "delivery.recorded":
            return DeliveryRecorded(
                **header,
                boundary=payload["boundary"],
                full=tuple(payload["full"]),
                partial=tuple(payload["partial"]),
            )
        case "assessment.recorded":
            return AssessmentRecorded(
                **header,
                assessment_id=payload["assessment_id"],
                question=payload["question"],
                disposition=Disposition(payload["disposition"]),
                evidence=tuple(Citation(e["unit"], e["delivery"]) for e in payload["evidence"]),
            )
        case "call.started":
            return CallStarted(
                **header,
                call_id=payload["call_id"],
                operation=payload["operation"],
                target=payload["target"],
                parent=payload["parent"],
            )
        case "call.ended":
            return CallEnded(
                **header,
                call_id=payload["call_id"],
                status=CallStatus(payload["status"]),
                error_class=payload["error_class"],
            )
        case other:
            raise ValueError(f"unknown event type {other}")


def _payload(fact: Fact) -> tuple[str, dict[str, Any]]:
    match fact:
        case ManifestPublished(manifest=m):
            return "manifest.published", {
                "documents": [
                    {"id": d.id, "rev": d.rev, "state": str(d.state)} for d in m.documents
                ],
                "units": [
                    {"ref": u.ref, "doc": u.doc, "rev": u.rev, "weight": u.weight} for u in m.units
                ],
                "questions": [
                    {
                        "id": q.key,
                        "subject": q.subject,
                        "objective": q.objective,
                        "requires": list(q.requires),
                        "blocked_by": list(q.blocked_by),
                        "weight": q.weight,
                    }
                    for q in m.questions
                ],
            }
        case RetrievalRecorded():
            return "retrieval.recorded", {"refs": list(fact.refs)}
        case DeliveryRecorded():
            return "delivery.recorded", {
                "boundary": fact.boundary,
                "ack": True,
                "full": list(fact.full),
                "partial": list(fact.partial),
            }
        case AssessmentRecorded():
            return "assessment.recorded", {
                "assessment_id": fact.assessment_id,
                "question": fact.question,
                "disposition": str(fact.disposition),
                "evidence": [{"unit": c.unit, "delivery": c.delivery} for c in fact.evidence],
            }
        case CallStarted():
            return "call.started", {
                "call_id": fact.call_id,
                "operation": fact.operation,
                "target": fact.target,
                "parent": fact.parent,
            }
        case CallEnded():
            return "call.ended", {
                "call_id": fact.call_id,
                "status": str(fact.status),
                "error_class": fact.error_class,
            }
    raise TypeError(f"unsupported fact type {type(fact).__name__}")


def decode_manifest(payload: Mapping[str, Any]) -> Manifest:
    return Manifest(
        documents=tuple(
            Document(d["id"], d["rev"], ParseState(d["state"])) for d in payload["documents"]
        ),
        units=tuple(Unit(u["ref"], u["doc"], u["rev"], u["weight"]) for u in payload["units"]),
        questions=tuple(
            Question(
                key=q["id"],
                subject=q["subject"],
                objective=q["objective"],
                requires=tuple(q["requires"]),
                blocked_by=tuple(q["blocked_by"]),
                weight=q["weight"],
            )
            for q in payload["questions"]
        ),
    )
