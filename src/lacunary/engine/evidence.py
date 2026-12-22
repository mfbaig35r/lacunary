"""Evidence rules beyond plain citation: absence certificates (EVD-03) and answer equivalence for
supersession and conflict (EVD-04)."""

from __future__ import annotations

from lacunary.domain import (
    AssessmentRecord,
    AssessmentRecorded,
    Completeness,
    ErrorCode,
    ParseState,
    Question,
    Rejected,
)
from lacunary.engine.state import ReviewState


def check_absence(state: ReviewState, question: Question, fact: AssessmentRecorded) -> None:
    """An absence counts only against a frozen, complete, fully parsed universe whose every unit
    was delivered in full. Missing referenced material blocks it; a search that found nothing
    does not qualify."""
    cert = fact.absence
    if cert is None:
        raise Rejected(ErrorCode.SCHEMA, fact.event_id, "an absent disposition needs a certificate")
    manifest = state.manifest
    assert manifest is not None
    if manifest.completeness is not Completeness.COMPLETE:
        raise Rejected(
            ErrorCode.INVALID_EVIDENCE, fact.event_id, "absence needs a complete inventory"
        )
    family = next((f for f in manifest.families if f.id == question.subject), None)
    if family is not None:
        missing = [m for m in family.members if m not in state.documents]
        if missing:
            raise Rejected(
                ErrorCode.BLOCKED,
                fact.event_id,
                f"absence cannot be shown while {', '.join(missing)} is missing",
            )
        if set(cert.documents) != set(family.members):
            raise Rejected(
                ErrorCode.INVALID_EVIDENCE,
                fact.event_id,
                f"the certificate must examine every member of {family.id}",
            )
    excluded = {x.document for x in manifest.exclusions}
    for doc_id in cert.documents:
        doc = state.documents.get(doc_id)
        if doc is None or doc_id in excluded:
            raise Rejected(ErrorCode.UNKNOWN_DOCUMENT, fact.event_id, doc_id)
        if doc.state is not ParseState.PARSED:
            raise Rejected(ErrorCode.BLOCKED, fact.event_id, f"{doc_id} is {doc.state}")
    region = {u.ref for u in state.units.values() if u.doc in cert.documents}
    if not region or not set(question.requires) <= region:
        raise Rejected(
            ErrorCode.INVALID_EVIDENCE, fact.event_id, "the examined documents have no units"
        )
    if {c.unit for c in fact.evidence} != region:
        raise Rejected(
            ErrorCode.INVALID_EVIDENCE,
            fact.event_id,
            "an absence must cite every unit of the examined documents",
        )


def equivalent(record: AssessmentRecord, fact: AssessmentRecorded) -> bool:
    """Two answers agree when they reach the same disposition, conclusion and finding."""
    return (record.disposition, record.conclusion, record.adverse) == (
        str(fact.disposition),
        fact.conclusion,
        fact.adverse,
    )
