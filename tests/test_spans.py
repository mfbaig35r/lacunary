"""Byte offsets, span coverage and the local manifest provider (MOD-02, OBS-02, EXT-01)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

import lacunary as ly
from lacunary.application import Ledger, build_report
from lacunary.domain import (
    DeliveryRecorded,
    ErrorCode,
    Fact,
    ManifestPublished,
    Rejected,
    RetrievalRecorded,
    Span,
)
from lacunary.domain.codec import decode_fact, encode_fact
from lacunary.engine import ReviewState, apply_batch, summarize
from lacunary.providers import ExportError, LocalExport
from lacunary.stores import SqliteStore

SCOPE = ly.Scope("t", "m", "c")
ASSIGNMENT = "Assignment. Neither party may assign without consent. "  # 55 bytes
CONTROL = "Contrôle. A change of control requires notice. "  # ô is two bytes
TAIL = "Signatures follow."
TEXT = ASSIGNMENT + CONTROL + TAIL
A_END = len(ASSIGNMENT.encode())
C_END = A_END + len(CONTROL.encode())

EXPORT: dict[str, Any] = {
    "format": "lacunary-export/1",
    "watermark": "export-1",
    "completeness": "complete",
    "documents": [
        {
            "id": "D1",
            "rev": "a",
            "state": "parsed",
            "text": TEXT,
            "text_rev": "t1",
            "segmentation_rev": "s1",
            "units": [
                {"ref": "U1", "start": 0, "end": A_END, "weight": 2, "locator": "clause 1"},
                {"ref": "U2", "start": A_END, "end": C_END, "weight": 3, "locator": "clause 2"},
            ],
        },
        {"id": "D2", "rev": "a", "state": "parsed", "text": "Excluded text.", "units": []},
    ],
    "exclusions": [
        {"document": "D2", "reason": "out of scope", "actor": "lead", "decided_at": "2026-12-20"}
    ],
    "questions": [
        {"id": "K1", "subject": "F1", "objective": "assignment", "requires": ["U1"],
         "blocked_by": [], "weight": 2},
        {"id": "K2", "subject": "F1", "objective": "control", "requires": ["U2"],
         "blocked_by": [], "weight": 3},
    ],
    "chunks": {
        "index_revision": "idx-1",
        "items": [
            {"id": "c1", "document": "D1", "rev": "a", "start": 0, "end": 30},
            {"id": "c2", "document": "D1", "rev": "a", "start": 20, "end": A_END + 10},
            {"id": "c3", "document": "D1", "rev": "a", "start": A_END, "end": C_END},
            {"id": "c4", "document": "D1", "rev": "a", "start": C_END, "end": len(TEXT.encode())},
            {"id": "c-old", "document": "D1", "rev": "z", "start": 0, "end": 10},
            {"id": "c-excluded", "document": "D2", "rev": "a", "start": 0, "end": 8},
        ],
    },
}  # fmt: skip


def _export(tmp_path: Path, data: dict[str, Any] = EXPORT) -> LocalExport:
    path = tmp_path / "export.json"
    path.write_text(json.dumps(data))
    return LocalExport.load(path)


@pytest.fixture
def export(tmp_path: Path) -> LocalExport:
    return _export(tmp_path)


def _span(start: int, end: int, rev: str = "a", document: str = "D1") -> Span:
    return Span(document, rev, start, end)


def _published(export: LocalExport) -> ReviewState:
    fact = ManifestPublished(
        event_id="M1", scope=SCOPE, snapshot="S1", seq=1, manifest=export.manifest()
    )
    return apply_batch(ReviewState(), [fact]).state


def _deliver(seq: int, *spans: Span) -> DeliveryRecorded:
    return DeliveryRecorded(
        event_id=f"E{seq}",
        scope=SCOPE,
        snapshot="S1",
        seq=seq,
        boundary="model",
        full=(),
        partial=(),
        spans=spans,
    )


def _apply(state: ReviewState, *facts: Fact) -> ReviewState:
    return apply_batch(state, list(facts)).state


def test_manifest_pins_text_by_length_and_digest(export: LocalExport) -> None:
    manifest = export.manifest()
    doc = manifest.documents[0]
    assert doc.length == len(TEXT.encode()) and doc.digest is not None
    assert (doc.text_rev, doc.segmentation_rev) == ("t1", "s1")
    assert manifest.units[1].locator == "clause 2"
    assert manifest.watermark == "export-1"
    fact = ManifestPublished(event_id="M1", scope=SCOPE, snapshot="S1", seq=1, manifest=manifest)
    stored = json.dumps(encode_fact(fact), ensure_ascii=False)
    assert "change of control" not in stored and "Contrôle" not in stored  # offsets, not text


def test_offsets_inside_a_character_are_refused(tmp_path: Path) -> None:
    data = copy.deepcopy(EXPORT)
    data["documents"][0]["units"][1]["start"] = A_END + 6  # second byte of "ô"
    with pytest.raises(ExportError) as error:
        _export(tmp_path, data)
    assert "falls inside a UTF-8 character" in str(error.value)


def test_overlapping_spans_in_one_request_make_a_full_delivery(export: LocalExport) -> None:
    state = _apply(_published(export), _deliver(2, _span(0, 30), _span(20, A_END + 10)))
    assert state.deliveries["E2"] == frozenset({"U1"})
    assert "U2" in state.partially_delivered


def test_x02_halves_in_separate_requests_stay_partial(export: LocalExport) -> None:
    state = _apply(_published(export), _deliver(2, _span(0, 30)), _deliver(3, _span(30, A_END)))
    assert "U1" not in state.delivered
    assert "U1" in state.partially_delivered


def test_x01_overlapping_chunks_retrieved_twice_count_each_unit_once(
    export: LocalExport,
) -> None:
    spans = export.map_chunks(["c1", "c2"]).spans
    retrievals = [
        RetrievalRecorded(event_id=f"R{i}", scope=SCOPE, snapshot="S1", seq=i, refs=(), spans=spans)
        for i in (2, 3)
    ]
    summary = summarize(_apply(_published(export), *retrievals))
    assert summary.retrieved.count.as_pair() == [2, 2]
    assert summary.activity["retrievals"] == 2


def test_t13_different_chunkings_of_the_same_bytes_agree(export: LocalExport) -> None:
    coarse = _apply(_published(export), _deliver(2, _span(0, C_END)))
    fine = _apply(
        _published(export), _deliver(2, _span(0, 10), _span(10, A_END), _span(A_END, C_END))
    )
    assert coarse.deliveries == fine.deliveries
    assert summarize(coarse).delivered == summarize(fine).delivered


def test_bytes_outside_every_unit_are_counted_as_unmapped(export: LocalExport) -> None:
    state = _apply(_published(export), _deliver(2, _span(C_END, C_END + 5)))
    assert state.unmapped_spans == 1
    ledger = Ledger(SqliteStore(":memory:"))
    report = build_report(state, ledger.verify(SCOPE))
    assert "1 observed byte ranges matched no canonical unit" in " ".join(report["limitations"])


@pytest.mark.parametrize(
    ("span", "code"),
    [
        (_span(0, 10, rev="z"), ErrorCode.BAD_REVISION),
        (_span(0, 10_000), ErrorCode.INVALID_SPAN),
        (_span(5, 5), ErrorCode.INVALID_SPAN),
        (_span(0, 10, document="D9"), ErrorCode.UNKNOWN_DOCUMENT),
    ],
)
def test_spans_must_name_the_current_revision_and_fit_it(
    export: LocalExport, span: Span, code: ErrorCode
) -> None:
    with pytest.raises(Rejected) as rejected:
        _apply(_published(export), _deliver(2, span))
    assert rejected.value.code is code


def test_spans_cannot_contradict_a_partial_acknowledgment(export: LocalExport) -> None:
    fact = DeliveryRecorded(
        event_id="E2",
        scope=SCOPE,
        snapshot="S1",
        seq=2,
        boundary="model",
        full=(),
        partial=("U1",),
        spans=(_span(0, A_END),),
    )
    with pytest.raises(Rejected) as rejected:
        _apply(_published(export), fact)
    assert rejected.value.code is ErrorCode.AMBIGUOUS_SPANS


def test_an_alias_cannot_be_reused_for_different_offsets(tmp_path: Path) -> None:
    state = _published(_export(tmp_path))
    moved = copy.deepcopy(EXPORT)
    moved["documents"][0]["units"][0]["end"] = A_END - 1
    republish = ManifestPublished(
        event_id="M2",
        scope=SCOPE,
        snapshot="S2",
        seq=2,
        manifest=_export(tmp_path, moved).manifest(),
    )
    with pytest.raises(Rejected) as rejected:
        _apply(state, republish)
    assert rejected.value.code is ErrorCode.REUSED_UNIT


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda u: u.pop("end"), ErrorCode.INVALID_MANIFEST),
        (lambda u: u.update(end=10_000), ErrorCode.INVALID_MANIFEST),
    ],
)
def test_engine_checks_offsets_against_the_document(
    export: LocalExport, change: Any, code: ErrorCode
) -> None:
    payload = encode_fact(
        ManifestPublished(
            event_id="M1", scope=SCOPE, snapshot="S1", seq=1, manifest=export.manifest()
        )
    )
    change(payload["payload"]["units"][0])
    with pytest.raises(Rejected) as rejected:
        apply_batch(ReviewState(), [decode_fact(payload)])
    assert rejected.value.code is code


def test_chunk_problems_come_back_with_reasons(export: LocalExport) -> None:
    mapping = export.map_chunks(["c1", "c4", "c-old", "c-excluded", "c-missing"])
    reasons = dict(mapping.problems)
    assert [s.start for s in mapping.spans] == [0, C_END]
    assert reasons["c4"] == "unmapped: covers no canonical unit"
    assert reasons["c-old"].startswith("retired revision D1@z")
    assert reasons["c-excluded"] == "D2 is excluded from review"
    assert reasons["c-missing"] == "unknown chunk in index idx-1"


def test_fetch_returns_exact_unit_text(export: LocalExport) -> None:
    fetched = export.fetch(["U2", "U9"])
    assert fetched.texts == {"U2": CONTROL}
    assert dict(fetched.problems)["U9"].startswith("not in this export")


def test_codec_round_trips_spans_and_offsets(export: LocalExport) -> None:
    for fact in (
        ManifestPublished(
            event_id="M1", scope=SCOPE, snapshot="S1", seq=1, manifest=export.manifest()
        ),
        _deliver(2, _span(0, 30), _span(20, 40)),
    ):
        assert decode_fact(encode_fact(fact)) == fact


def test_sdk_resolves_chunks_end_to_end(export: LocalExport) -> None:
    review = ly.configure("sqlite:///:memory:")

    @review.retrieve(chunks=lambda hits: [h["chunk"] for h in hits], chunk_map=export)
    def search(query: str) -> list[dict[str, str]]:
        return [{"chunk": "c1"}, {"chunk": "c2"}, {"chunk": "c-missing"}]

    @review.submit(receipt=lambda call: ly.Handoff(chunks=call.args[0]), chunk_map=export)
    def ask(chunk_ids: list[str]) -> str:
        return "sent"

    @review.analyze(result=lambda key: ly.Assessment(key, ["U1"]))
    def answer(key: str) -> str:
        return key

    with review.session(SCOPE, actor="a") as run:
        run.publish(export.manifest(), "S1")
        search("assignment")
        ask(["c1", "c2"])
        answer("K1")
        summary = run.coverage()
    assert summary.retrieved.count.as_pair() == [2, 2]
    assert summary.delivered.count.as_pair() == [1, 2]
    assert summary.current == {"K1": review.ledger.state(SCOPE).current["K1"]}
    assert review.health.unresolved_chunks == 1
    assert review.health.last_problem is not None and "c-missing" in review.health.last_problem
    review.close()


def test_retrieve_needs_exactly_one_selector() -> None:
    review = ly.configure("sqlite:///:memory:")
    with pytest.raises(ValueError, match="exactly one"):
        review.retrieve(refs=lambda r: r, spans=lambda r: r)
    with pytest.raises(ValueError, match="chunk_map"):
        review.retrieve(chunks=lambda r: r)
    review.close()
