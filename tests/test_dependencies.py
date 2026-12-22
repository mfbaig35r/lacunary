"""Dependency tracking and invalidation: families, reviewed rules, upstream answers (DEP-01, DEP-02,
test T10)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from lacunary.application import Ledger, build_report, render_markdown
from lacunary.domain import (
    AssessmentRecorded,
    Citation,
    DeliveryRecorded,
    DependencyKind,
    Disposition,
    ErrorCode,
    Fact,
    ManifestPublished,
    Rejected,
    ReopenCode,
    Scope,
)
from lacunary.domain.codec import decode_fact, decode_manifest, encode_fact
from lacunary.engine import ReviewState, apply_batch, explain, summarize
from lacunary.stores import SqliteStore

SCOPE = Scope("t", "m", "c")
FAMILY = [f"D{i:02}" for i in range(20)]


def manifest(amended: bool = False, rules: bool = True, **extra: Any) -> dict[str, Any]:
    """A family F1 of 20 documents plus one outside document. D07 is the amendment."""
    rev = {d: "b" if amended and d == "D07" else "a" for d in FAMILY}
    units = [{"ref": f"U{d[1:]}{rev[d]}", "doc": d, "rev": rev[d], "weight": 1} for d in FAMILY]
    units.append({"ref": "UX", "doc": "X1", "rev": "a", "weight": 1})
    docs = [{"id": d, "rev": rev[d], "state": "parsed"} for d in FAMILY]
    docs.append({"id": "X1", "rev": "a", "state": "parsed"})
    questions = [
        {
            "id": "Qa",
            "subject": "F1",
            "objective": "assignment",
            "requires": ["U00a"],
            "blocked_by": [],
            "weight": 3,
        },
        {
            "id": "Qb",
            "subject": "F1",
            "objective": "control",
            "requires": ["U05a"],
            "blocked_by": [],
            "weight": 5,
        },
        {
            "id": "Qc",
            "subject": "F1",
            "objective": "liability",
            "requires": ["U10a"],
            "blocked_by": [],
            "weight": 2,
        },
        {
            "id": "Qx",
            "subject": "F2",
            "objective": "control",
            "requires": ["UX"],
            "blocked_by": [],
            "weight": 1,
        },
        {
            "id": "Qs",
            "subject": "portfolio",
            "objective": "summary",
            "requires": ["UX"],
            "blocked_by": [],
            "weight": 4,
        },
        {
            "id": "Qt",
            "subject": "portfolio",
            "objective": "sign-off-pack",
            "requires": ["UX"],
            "blocked_by": [],
            "weight": 1,
        },
    ]
    body: dict[str, Any] = {
        "documents": docs,
        "units": units,
        "questions": questions,
        "expected": [{"id": "E1", "description": "Schedule 3 to D00"}],
        "families": [{"id": "F1", "members": [*FAMILY, "E1"]}, {"id": "F2", "members": ["X1"]}],
    }
    if amended and rules:
        body["rules"] = [{"document": "D07", "affects": ["Qb"], "reviewed_by": "review-lead"}]
    return body | extra  # fmt: skip


class Stream:
    def __init__(self) -> None:
        self.state = ReviewState()
        self.seq = 0

    def add(self, *facts: Fact) -> None:
        self.state = apply_batch(self.state, list(facts)).state

    def next(self) -> int:
        self.seq += 1
        return self.seq

    def publish(self, body: dict[str, Any], snapshot: str) -> None:
        self.add(
            ManifestPublished(
                event_id=f"M{snapshot}",
                scope=SCOPE,
                snapshot=snapshot,
                seq=self.next(),
                manifest=decode_manifest(body),
            )
        )

    def answer(
        self,
        key: str,
        unit: str,
        aid: str,
        upstream: tuple[str, ...] = (),
        supersedes: str | None = None,
        conclusion: str | None = None,
    ) -> None:
        delivery = f"D-{aid}"
        snapshot = self.state.snapshot
        assert snapshot is not None
        self.add(
            DeliveryRecorded(
                event_id=delivery,
                scope=SCOPE,
                snapshot=snapshot,
                seq=self.next(),
                boundary="model",
                full=(unit,),
                partial=(),
            ),
            AssessmentRecorded(
                event_id=f"E-{aid}",
                scope=SCOPE,
                snapshot=snapshot,
                seq=self.next(),
                assessment_id=aid,
                question=key,
                disposition=Disposition.PRESENT,
                evidence=(Citation(unit, delivery),),
                upstream=upstream,
                supersedes=supersedes,
                conclusion=conclusion,
            ),
        )


def answered() -> Stream:
    """Every question answered; Qs relies on Qb's answer and Qt on Qs's."""
    stream = Stream()
    stream.publish(manifest(), "S1")
    stream.answer("Qa", "U00a", "A-a")
    stream.answer("Qb", "U05a", "A-b")
    stream.answer("Qc", "U10a", "A-c")
    stream.answer("Qx", "UX", "A-x")
    stream.answer("Qs", "UX", "A-s", upstream=("A-b",))
    stream.answer("Qt", "UX", "A-t", upstream=("A-s",))
    return stream


def test_t10_reviewed_rule_reopens_only_the_named_answer_and_its_descendants() -> None:
    stream = answered()
    stream.publish(manifest(amended=True), "S2")
    state = stream.state
    assert set(state.current) == {"Qa", "Qc", "Qx"}
    assert state.reopened["Qb"].codes == (ReopenCode.RULE_AFFECTED,)
    assert (
        "D07 revised a to b; the rule reviewed by review-lead names Qb" in state.reopened["Qb"].path
    )
    assert state.reopened["Qs"].codes == (ReopenCode.UPSTREAM_CHANGED,)
    assert state.reopened["Qt"].path[-2:] == ("Qs relied on A-b", "Qt relied on A-s")


def test_t10_without_a_rule_the_whole_family_is_reassessed() -> None:
    stream = answered()
    stream.publish(manifest(amended=True, rules=False), "S2")
    state = stream.state
    assert set(state.current) == {"Qx"}
    for key in ("Qa", "Qb", "Qc"):
        assert state.reopened[key].codes == (ReopenCode.FAMILY_CHANGED,)
        assert "no reviewed rule limits its reach" in state.reopened[key].path[0]
    assert {"Qs", "Qt"} <= state.reopened.keys()
    assert state.transition is not None
    assert state.transition.documents_revised == ("D07",)
    assert set(state.transition.reopened) == {"Qa", "Qb", "Qc", "Qs", "Qt"}


def test_unchanged_snapshot_reopens_nothing() -> None:
    stream = answered()
    stream.publish(manifest(), "S2")
    assert len(stream.state.current) == 6 and not stream.state.reopened


def test_assessments_record_typed_edges_including_missing_members() -> None:
    record = answered().state.assessments["A-b"]
    kinds = {(d.kind, d.target) for d in record.dependencies}
    assert (DependencyKind.UNIT, "U05a") in kinds
    assert (DependencyKind.DELIVERY, "D-A-b") in kinds
    assert (DependencyKind.OBJECTIVE, "control") in kinds
    assert (DependencyKind.DOCUMENT, "D07@a") in kinds
    assert (DependencyKind.EXPECTED, "E1") in kinds
    downstream = answered().state.assessments["A-s"].dependencies
    assert (DependencyKind.ASSESSMENT, "A-b") in {(d.kind, d.target) for d in downstream}


def test_supplying_an_expected_member_reopens_the_family() -> None:
    stream = answered()
    supplied = manifest(expected=[])
    supplied["documents"].append({"id": "E1", "rev": "a", "state": "parsed"})
    supplied["rules"] = [{"document": "E1", "affects": ["Qa"], "reviewed_by": "review-lead"}]
    stream.publish(supplied, "S2")
    assert set(stream.state.reopened) == {"Qa"}
    assert "E1 was supplied" in stream.state.reopened["Qa"].path[0]


def test_a_new_family_member_reopens_answers_about_the_family() -> None:
    stream = answered()
    grown = manifest()
    grown["documents"].append({"id": "D20", "rev": "a", "state": "parsed"})
    grown["families"][0]["members"].append("D20")
    stream.publish(grown, "S2")
    assert {"Qa", "Qb", "Qc"} <= stream.state.reopened.keys()
    assert stream.state.reopened["Qa"].path[0].startswith("D20 joined F1")


def test_superseding_an_answer_reopens_what_relied_on_it() -> None:
    stream = answered()
    stream.answer("Qb", "U05a", "A-b2", supersedes="A-b")
    assert stream.state.current["Qb"] == "A-b2"
    assert stream.state.reopened["Qs"].path[0] == "Qb re-answered: A-b superseded by A-b2"
    assert "Qt" in stream.state.reopened


def test_removing_a_question_reopens_answers_that_relied_on_it() -> None:
    stream = answered()
    smaller = manifest()
    smaller["questions"] = [q for q in smaller["questions"] if q["id"] != "Qb"]
    stream.publish(smaller, "S2")
    assert "Qb" not in stream.state.reopened
    assert stream.state.reopened["Qs"].path == ("Qb left the review scope", "Qs relied on A-b")


@pytest.mark.parametrize("upstream", [("A-gone",), ("A-s",)])
def test_upstream_must_be_a_current_answer_to_another_question(upstream: tuple[str, ...]) -> None:
    stream = answered()
    with pytest.raises(Rejected) as rejected:
        stream.answer("Qs", "UX", "A-s2", upstream=upstream)
    assert rejected.value.code is ErrorCode.STALE_UPSTREAM


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda m: m["families"][0]["members"].append("D99"), ErrorCode.UNKNOWN_DOCUMENT),
        (lambda m: m["families"].append({"id": "F1", "members": []}), ErrorCode.INVALID_MANIFEST),
        (
            lambda m: m.update(rules=[{"document": "D07", "affects": ["Q9"], "reviewed_by": "x"}]),
            ErrorCode.INVALID_MANIFEST,
        ),
        (
            lambda m: m.update(rules=[{"document": "D99", "affects": [], "reviewed_by": "x"}]),
            ErrorCode.UNKNOWN_DOCUMENT,
        ),
    ],
)
def test_families_and_rules_must_name_real_things(change: Any, code: ErrorCode) -> None:
    body = copy.deepcopy(manifest())
    change(body)
    with pytest.raises(Rejected) as rejected:
        Stream().publish(body, "S1")
    assert rejected.value.code is code


def test_report_shows_the_change_and_each_reason_path() -> None:
    stream = answered()
    stream.publish(manifest(amended=True), "S2")
    report = build_report(stream.state, Ledger(SqliteStore(":memory:")).verify(SCOPE))
    assert report["last_change"]["documents_revised"] == ["D07"]
    text = render_markdown(report)
    assert "## Changes from S1 to S2" in text
    assert "- Answers reopened: Qb, Qs, Qt" in text
    assert "Qs relied on A-b" in text
    assert explain(stream.state, "Qt").reopen is not None


def test_codec_round_trips_families_rules_and_upstream() -> None:
    stream = answered()
    stream.publish(manifest(amended=True), "S2")
    for fact in stream.state.seen.values():
        assert decode_fact(encode_fact(fact)) == fact
    assert summarize(stream.state).questions.count.as_pair() == [3, 6]
