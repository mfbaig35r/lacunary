"""Document accounting: completeness, partial parses, exclusions, missing documents and
applicability (INV-02, INV-03, test T05)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from lacunary.application import Ledger, build_report, render_markdown
from lacunary.domain import (
    APPLICABILITY_BLOCKER,
    AssessmentRecorded,
    Citation,
    DeliveryRecorded,
    Disposition,
    ErrorCode,
    Fact,
    ManifestPublished,
    Operation,
    Rejected,
    ReopenCode,
    Scope,
    Status,
)
from lacunary.domain.codec import decode_manifest, encode_manifest
from lacunary.engine import ReviewState, apply_batch, rank, summarize
from lacunary.stores import SqliteStore

SCOPE = Scope("t", "m", "c")

T05: dict[str, Any] = {
    "completeness": "complete",
    "watermark": "export-2026-12-21",
    "documents": [
        {"id": "D1", "rev": "a", "state": "parsed"},
        {"id": "D2", "rev": "a", "state": "unparsed"},
        {"id": "D3", "rev": "a", "state": "parsed"},
    ],
    "exclusions": [
        {
            "document": "D3",
            "reason": "duplicate of D1 supplied twice",
            "actor": "review-lead",
            "decided_at": "2026-12-20T10:00:00Z",
            "weight": 4,
        }
    ],
    "expected": [{"id": "SCH2", "description": "Schedule 2, referenced by clause 4 of D1"}],
    "units": [
        {"ref": "U1", "doc": "D1", "rev": "a", "weight": 2},
        {"ref": "U2", "doc": "D1", "rev": "a", "weight": 3},
    ],
    "questions": [
        {"id": "K1", "subject": "F1", "objective": "assignment", "requires": ["U1"],
         "blocked_by": [], "weight": 2},
        {"id": "K2", "subject": "F1", "objective": "pricing", "requires": ["U2"],
         "blocked_by": ["SCH2"], "weight": 3},
        {"id": "K3", "subject": "F2", "objective": "liability", "requires": [],
         "blocked_by": ["D2"], "weight": 2},
        {"id": "K4", "subject": "F1", "objective": "export-control", "requires": ["U2"],
         "blocked_by": [], "weight": 1, "applicability": "unknown",
         "applicability_reason": "depends on the customer's jurisdiction"},
        {"id": "K5", "subject": "F1", "objective": "public-sector", "requires": [],
         "blocked_by": [], "weight": 5, "applicability": "inapplicable",
         "applicability_reason": "customer is a private company"},
    ],
}  # fmt: skip


def _publish(payload: dict[str, Any], seq: int = 1, snapshot: str = "S1") -> Fact:
    return ManifestPublished(
        event_id=f"M{seq}",
        scope=SCOPE,
        snapshot=snapshot,
        seq=seq,
        manifest=decode_manifest(payload),
    )


def _state(*facts: Fact) -> ReviewState:
    return apply_batch(ReviewState(), list(facts)).state


def _rejected(payload: dict[str, Any]) -> ErrorCode:
    with pytest.raises(Rejected) as rejected:
        _state(_publish(payload))
    return rejected.value.code


def _answer(seq: int, question: str, unit: str, snapshot: str = "S1") -> list[Fact]:
    return [
        DeliveryRecorded(
            event_id=f"D{seq}",
            scope=SCOPE,
            snapshot=snapshot,
            seq=seq,
            boundary="model",
            full=(unit,),
            partial=(),
        ),
        AssessmentRecorded(
            event_id=f"A{seq}",
            scope=SCOPE,
            snapshot=snapshot,
            seq=seq + 1,
            assessment_id=f"A{seq}",
            question=question,
            disposition=Disposition.PRESENT,
            evidence=(Citation(unit, f"D{seq}"),),
        ),
    ]


def test_t05_three_supplied_documents_one_missing_and_every_known_question() -> None:
    summary = summarize(_state(_publish(T05)))
    stock = summary.inventory
    assert stock is not None
    assert stock.documents == {"parsed": 1, "partial": 0, "unparsed": 1}
    assert [x.document for x in stock.excluded] == ["D3"]
    assert [e.id for e in stock.expected_missing] == ["SCH2"]
    assert stock.excluded_weight == 4
    assert stock.inapplicable == {"K5": "customer is a private company"}
    assert stock.undecided == ("K4",)
    assert summary.questions.count.as_pair() == [0, 4]
    assert summary.questions.weight.as_pair() == [0, 8]
    assert summary.statuses == {
        "K1": Status.UNTOUCHED,
        "K2": Status.BLOCKED,
        "K3": Status.BLOCKED,
        "K4": Status.BLOCKED,
    }


def test_each_blocker_gets_its_own_operation_and_reason() -> None:
    blocked = {g.id: g for g in rank(_state(_publish(T05))).blocked}
    assert blocked["K2"].operation is Operation.OBTAIN_MISSING
    assert "SCH2 is expected but missing (Schedule 2, referenced by clause 4 of D1)" in (
        blocked["K2"].reason
    )
    assert blocked["K3"].operation is Operation.REPAIR_SOURCE
    assert "D2 is unparsed" in blocked["K3"].reason
    assert blocked["K4"].operation is Operation.RESOLVE_APPLICABILITY
    assert blocked["K4"].blockers == (APPLICABILITY_BLOCKER,)
    assert "depends on the customer's jurisdiction" in blocked["K4"].reason


def test_undecided_and_inapplicable_questions_cannot_be_answered() -> None:
    state = _state(_publish(T05))
    with pytest.raises(Rejected) as undecided:
        apply_batch(state, _answer(2, "K4", "U2"))
    assert undecided.value.code is ErrorCode.BLOCKED
    with pytest.raises(Rejected) as inapplicable:
        apply_batch(state, _answer(2, "K5", "U2"))
    assert inapplicable.value.code is ErrorCode.UNKNOWN_QUESTION


def test_partial_parse_keeps_its_units_and_names_unmapped_regions() -> None:
    payload = copy.deepcopy(T05)
    payload["documents"][0].update(state="partial", unmapped=["pages 4-6"])
    payload["questions"][1]["blocked_by"] = ["D1"]
    state = _state(_publish(payload))
    assert summarize(state).delivered.count.as_pair() == [0, 2]
    blocked = {g.id: g for g in rank(state).blocked}
    assert blocked["K2"].operation is Operation.REPAIR_SOURCE
    assert "D1 is partially parsed (unmapped: pages 4-6)" in blocked["K2"].reason


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda p: p["units"].append({"ref": "U9", "doc": "D3", "rev": "a", "weight": 1}),
         ErrorCode.EXCLUDED_MEMBER),
        (lambda p: p["units"].append({"ref": "U9", "doc": "D2", "rev": "a", "weight": 1}),
         ErrorCode.BAD_REVISION),
        (lambda p: p["documents"][0].update(unmapped=["page 2"]), ErrorCode.INVALID_MANIFEST),
        (lambda p: p.update(unenumerated=["a data room folder"]), ErrorCode.INVALID_MANIFEST),
        (lambda p: p["questions"][3].pop("applicability_reason"), ErrorCode.INVALID_MANIFEST),
        (lambda p: p["expected"].append({"id": "D1", "description": "clash"}),
         ErrorCode.DUPLICATE_DOCUMENT),
        (lambda p: p["exclusions"][0].update(document="D9"), ErrorCode.UNKNOWN_DOCUMENT),
        (lambda p: p["questions"][0].update(blocked_by=["SCH9"]), ErrorCode.UNKNOWN_DOCUMENT),
    ],
)  # fmt: skip
def test_inconsistent_accounting_is_rejected(change: Any, code: ErrorCode) -> None:
    payload = copy.deepcopy(T05)
    change(payload)
    assert _rejected(payload) is code


def test_applicability_changes_reopen_or_remove_an_answer() -> None:
    answered = [_publish(T05), *_answer(2, "K1", "U1")]
    undecided = copy.deepcopy(T05)
    undecided["questions"][0].update(applicability="unknown", applicability_reason="new facts")
    state = _state(*answered, _publish(undecided, seq=4, snapshot="S2"))
    assert state.reopened["K1"].codes == (ReopenCode.NEWLY_BLOCKED,)
    assert summarize(state).statuses["K1"] is Status.BLOCKED

    ruled_out = copy.deepcopy(T05)
    ruled_out["questions"][0].update(applicability="inapplicable", applicability_reason="waived")
    state = _state(*answered, _publish(ruled_out, seq=4, snapshot="S2"))
    assert "K1" not in state.current and "K1" not in state.reopened
    assert summarize(state).questions.count.as_pair() == [0, 3]


def test_incomplete_inventory_withholds_percentages_but_keeps_pairs() -> None:
    payload = copy.deepcopy(T05)
    payload.update(completeness="partial", unenumerated=["the 2019 renewals folder"])
    store = SqliteStore(":memory:")
    ledger = Ledger(store)
    ledger.submit(SCOPE, "c1", [_publish(payload)])
    report = build_report(ledger.state(SCOPE), ledger.verify(SCOPE))
    questions = report["coverage"]["questions"]["count"]
    assert questions == {
        "pair": [0, 4],
        "percent": None,
        "unavailable": "inventory enumeration is partial",
    }
    notes = " ".join(report["limitations"])
    assert "Not enumerated: the 2019 renewals folder." in notes
    assert (
        "D3 is excluded from review: duplicate of D1 supplied twice "
        "(review-lead, 2026-12-20T10:00:00Z, weight 4)."
    ) in notes
    assert "1 supplied document is unreadable" in notes
    assert "Expected but not supplied: SCH2." in notes
    text = render_markdown(report)
    assert "Inventory partial: 3 supplied documents (1 parsed, 0 partial, 1 unreadable" in text
    assert "0/4 (inventory enumeration is partial)" in text
    store.close()


def test_complete_inventory_shows_percentages() -> None:
    store = SqliteStore(":memory:")
    ledger = Ledger(store)
    ledger.submit(SCOPE, "c1", [_publish(T05)])
    report = build_report(ledger.state(SCOPE), ledger.verify(SCOPE))
    assert report["coverage"]["questions"]["count"]["percent"] == "0.0"
    assert report["inventory"]["supplied_documents"]["total"] == 3
    store.close()


def test_rich_manifest_round_trips_and_fixture_shape_is_unchanged() -> None:
    manifest = decode_manifest(T05)
    assert decode_manifest(encode_manifest(manifest)) == manifest
    plain: dict[str, Any] = {k: v for k, v in T05.items() if k in ("documents", "units")}
    plain["questions"] = []
    assert encode_manifest(decode_manifest(plain)) == plain
