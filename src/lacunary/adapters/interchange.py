"""The reduced projection interchange format (CAT-02) used by engine tests and fixtures.

It carries trusted, prevalidated synthetic facts and omits transport identity and integrity. Never
accept it at a public write endpoint. Validate each event against `contracts/projection.schema.json`
before decoding; `decode_event` assumes a schema-valid mapping.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from lacunary.domain import (
    AssessmentRecorded,
    Citation,
    Coverage,
    DeliveryRecorded,
    Disposition,
    Document,
    Fact,
    Manifest,
    ManifestPublished,
    ParseState,
    Question,
    RetrievalRecorded,
    Scope,
    Unit,
)
from lacunary.engine import ReviewState, rank, summarize


def loads(text: str) -> Any:
    """Strict JSON: duplicate keys and non-finite numbers are errors (EVT-02)."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate JSON key")
        return dict(pairs)

    def no_constants(name: str) -> Any:
        raise ValueError(f"non-finite number {name}")

    return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constants)


def decode_event(event: Mapping[str, Any]) -> Fact:
    header: dict[str, Any] = {
        "event_id": event["event_id"],
        "seq": event["seq"],
        "scope": Scope(**event["scope"]),
        "snapshot": event["snapshot"],
    }
    payload = event["payload"]
    match event["event_type"]:
        case "manifest.published":
            return ManifestPublished(**header, manifest=_manifest(payload))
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
        case other:
            raise ValueError(f"unknown event type {other}")


def project(state: ReviewState) -> dict[str, Any]:
    """The current-state projection in the fixture's expected shape."""
    summary = summarize(state)
    ranked = rank(state)
    return {
        "seq": summary.seq,
        "snapshot": summary.snapshot,
        "retrieved": _coverage(summary.retrieved),
        "delivered": _coverage(summary.delivered),
        "analyzed": _coverage(summary.analyzed),
        "questions": _coverage(summary.questions),
        "current": summary.current,
        "stale": list(summary.stale),
        "actionable": [g.id for g in ranked.actionable],
        "blocked": {g.id: list(g.blockers) for g in ranked.blocked},
        "next": ranked.actionable[0].id if ranked.actionable else None,
    }


def _manifest(payload: Mapping[str, Any]) -> Manifest:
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


def _coverage(coverage: Coverage) -> dict[str, list[int]]:
    return {"count": coverage.count.as_pair(), "weight": coverage.weight.as_pair()}
