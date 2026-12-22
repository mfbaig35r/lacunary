"""Gate B engine semantics: absence certificates, conflicts and adjudication, bounded impact,
cache hits, unverified claims, source checks and manifest deltas (EVD-03, EVD-04, DEP-03, OBS-04,
ARC-03, INV-05, DB-02, test T07)."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest

import lacunary as ly
from lacunary.adapters.contract import validate_record
from lacunary.adapters.interchange import project
from lacunary.domain import (
    Absence,
    ErrorCode,
    ManifestDelta,
    Operation,
    Question,
    Rejected,
    ReopenCode,
    RetrievalRecorded,
    SourceCheck,
    Status,
    Unit,
)
from lacunary.domain.codec import encode_fact
from lacunary.engine import Policy, rank, restore, snapshot, summarize
from tests.support import EVENTS, EXPECTED
from tests.test_sdk import S1, S2, SCOPE, counter_ids

SCAN = "DPA"  # a data processing agreement family: two documents plus an expected schedule


def dpa(missing_schedule: bool = True, completeness: str = "complete") -> ly.Manifest:
    body: dict[str, Any] = {
        "completeness": completeness,
        "documents": [
            {"id": "P1", "rev": "a", "state": "parsed"},
            {"id": "P2", "rev": "a", "state": "parsed"},
        ],
        "units": [
            {"ref": "P1-1", "doc": "P1", "rev": "a", "weight": 1},
            {"ref": "P1-2", "doc": "P1", "rev": "a", "weight": 1},
            {"ref": "P2-1", "doc": "P2", "rev": "a", "weight": 1},
        ],
        "questions": [
            {"id": "Q-breach", "subject": SCAN, "objective": "breach-notice", "requires": [],
             "blocked_by": [], "weight": 4},
        ],
        "families": [{"id": SCAN, "members": ["P1", "P2"]}],
    }  # fmt: skip
    if missing_schedule:
        body["expected"] = [{"id": "P3", "description": "Schedule 3, security annex"}]
        body["families"][0]["members"].append("P3")
    return ly.decode_manifest(body)


CERT = Absence(expected="breach notification clause", rule="dpa-rules/3", documents=("P1", "P2"))
EXAMINED = ["P1-1", "P1-2", "P2-1"]


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def _absent(run: ly.Session) -> None:
    run.record(run.answer(ly.Assessment("Q-breach", EXAMINED, "absent", absence=CERT)))


def _refused(run: ly.Session, code: ErrorCode) -> None:
    with pytest.raises(Rejected) as rejected:
        _absent(run)
    assert rejected.value.code is code


def test_t07_absence_needs_the_complete_examined_universe(review: ly.Review) -> None:
    with review.session(SCOPE, actor="reviewer") as run:
        run.publish(dpa(), "S1")
        run.record_retrieval(EXAMINED)  # top-k search found nothing: not evidence
        with pytest.raises(Rejected):
            _absent(run)
        run.record_delivery(EXAMINED)
        _refused(run, ErrorCode.BLOCKED)  # the security annex is expected but missing
        run.publish(dpa(missing_schedule=False, completeness="partial"), "S2")
        _refused(run, ErrorCode.INVALID_EVIDENCE)  # the inventory is not complete
        run.publish(dpa(missing_schedule=False), "S3")
        _absent(run)
        summary = run.coverage()
        assert summary.current.keys() == {"Q-breach"}
        assert summary.questions.count.as_pair() == [1, 1]
        assert summary.analyzed.count.as_pair() == [0, 3]  # absence proves a question, not units

        with_annex = dpa(missing_schedule=False)
        annex = ly.decode_manifest(
            {
                "documents": [
                    *[{"id": d.id, "rev": d.rev, "state": "parsed"} for d in with_annex.documents],
                    {"id": "P3", "rev": "a", "state": "parsed"},
                ],
                "units": [
                    *[{"ref": u.ref, "doc": u.doc, "rev": u.rev} for u in with_annex.units],
                    {"ref": "P3-1", "doc": "P3", "rev": "a"},
                ],
                "questions": [
                    {"id": "Q-breach", "subject": SCAN, "objective": "breach-notice",
                     "requires": [], "blocked_by": [], "weight": 4},
                ],
                "families": [{"id": SCAN, "members": ["P1", "P2", "P3"]}],
            }
        )  # fmt: skip
        run.publish(annex, "S4")
        reopen = run.explain("Q-breach").reopen
        assert reopen is not None and ReopenCode.FAMILY_CHANGED in reopen.codes
        assert "P3 joined DPA" in reopen.path[0]


def test_absence_reopens_when_an_examined_document_changes(review: ly.Review) -> None:
    with review.session(SCOPE, actor="reviewer") as run:
        run.publish(dpa(missing_schedule=False), "S1")
        run.record_delivery(EXAMINED)
        _absent(run)
        run.revise(
            ManifestDelta(
                upsert_documents=(ly.Document("P2", "b", ly.ParseState.PARSED),),
                remove_units=("P2-1",),
                upsert_units=(Unit("P2-1b", "P2", "b"),),
            ),
            "S2",
        )
        reopen = run.explain("Q-breach").reopen
    assert reopen is not None
    assert {ReopenCode.FAMILY_CHANGED, ReopenCode.EXAMINED_CHANGED} <= set(reopen.codes)


def _answered(review: ly.Review, conclusion: str = "consent required") -> ly.Session:
    run = review.session(SCOPE, actor="reviewer").__enter__()
    run.publish(S1, "S1")
    run.record_delivery(["U1", "U2", "U3a"])
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion=conclusion)))
    first = review.ledger.state(SCOPE).current["K1"]
    run.record(run.answer(ly.Assessment("K2", ["U2", "U3a"], upstream=[first])))
    return run


def test_an_agreeing_answer_replaces_without_reopening(review: ly.Review) -> None:
    run = _answered(review)
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="consent required")))
    state = review.ledger.state(SCOPE)
    assert state.current.keys() == {"K1", "K2"} and not state.reopened
    assert state.downstream[state.current["K1"]] == {state.current["K2"]}


def test_a_disagreeing_answer_is_a_conflict_until_adjudicated(review: ly.Review) -> None:
    run = _answered(review)
    first = review.ledger.state(SCOPE).current["K1"]
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="no consent needed")))
    state = review.ledger.state(SCOPE)
    second = state.conflicts["K1"][1]
    assert summarize(state).statuses["K1"] is Status.CONFLICT
    assert "K2" in state.reopened  # it relied on a contested answer
    gap = next(g for g in rank(state).actionable if g.id == "K1")
    assert (gap.operation, gap.urgency) == (Operation.ADJUDICATE, "conflict")
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="third view")))
    assert len(review.ledger.state(SCOPE).conflicts["K1"]) == 3
    with pytest.raises(Rejected) as wrong:
        run.adjudicate("K1", "A-missing", "typo")
    assert wrong.value.code is ErrorCode.UNKNOWN_ASSESSMENT
    run.adjudicate("K1", second, "clause 9.2 overrides 9.1")
    state = review.ledger.state(SCOPE)
    assert state.current["K1"] == second and "K1" not in state.conflicts
    assert state.adjudications["K1"].rationale == "clause 9.2 overrides 9.1"
    assert first in state.assessments  # history is kept
    with pytest.raises(Rejected) as none:
        run.adjudicate("K1", second, "again")
    assert none.value.code is ErrorCode.NO_CONFLICT


def test_explicit_supersession_must_name_the_current_answer(review: ly.Review) -> None:
    run = _answered(review)
    with pytest.raises(Rejected) as rejected:
        run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="x", supersedes="A-old")))
    assert rejected.value.code is ErrorCode.UNKNOWN_ASSESSMENT
    current = review.ledger.state(SCOPE).current["K1"]
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="revised", supersedes=current)))
    state = review.ledger.state(SCOPE)
    assert "K1" not in state.conflicts and "K2" in state.reopened


def _bounded() -> ly.Review:
    from lacunary.application import Ledger
    from lacunary.sdk import Mode, Review
    from lacunary.stores import SqliteStore

    return Review(
        Ledger(SqliteStore(":memory:"), policy=Policy(max_impact=1)),
        Mode.OBSERVE,
        None,
        counter_ids(),
    )


def test_impact_beyond_the_bound_blocks_and_requests_review() -> None:
    review = _bounded()
    run = _answered(review)
    run.record_delivery(["U1"])
    k1 = review.ledger.state(SCOPE).current["K1"]
    changed = run.record(
        run.answer(ly.Assessment("K1", ["U1"], conclusion="changed", supersedes=k1))
    )
    state = review.ledger.state(SCOPE)
    assert not state.current  # the full impact set is unknown, so nothing counts
    assert state.reopened["K2"].codes == (ReopenCode.UPSTREAM_CHANGED,)  # within the bound
    [cause] = changed.accepted
    assert {k: h.cause for k, h in state.held.items()} == {"K1": cause}  # beyond it: held
    gap = run.explain("K1")
    assert gap.status is Status.BLOCKED and gap.blockers == (f"impact-review:{cause}",)
    action = run.next_action()
    assert action.gap is not None and action.gap.question == "K2"  # reopened work goes on
    [blocked] = [g for g in action.blocked if g.question == "K1"]  # K3 waits on D3 as before
    assert blocked.operation is Operation.REVIEW_IMPACT
    assert "held because the reach of" in blocked.reason
    assert "held for impact review" in run.report()["labels"][-1]
    with pytest.raises(Rejected) as refused:  # no new decision until the review
        run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="again")))
    assert refused.value.code is ErrorCode.BLOCKED
    review.close()


def test_a_review_must_place_every_held_answer_once() -> None:
    review = _bounded()
    run = _answered(review)
    k1 = review.ledger.state(SCOPE).current["K1"]
    [cause] = run.record(
        run.answer(ly.Assessment("K1", ["U1"], conclusion="changed", supersedes=k1))
    ).accepted
    for keep, reopen, code in [
        ((), (), ErrorCode.INCOMPLETE_REVIEW),
        (("K1",), ("K1",), ErrorCode.INCOMPLETE_REVIEW),
        (("K1", "K2"), (), ErrorCode.INCOMPLETE_REVIEW),
    ]:
        with pytest.raises(Rejected) as refused:
            run.review_impact(cause, keep, reopen, "checked")
        assert refused.value.code is code
    with pytest.raises(Rejected) as refused:
        run.review_impact("E-unknown", ("K1",), (), "checked")
    assert refused.value.code is ErrorCode.NO_IMPACT_HOLD
    review.close()


def test_a_review_keeps_or_reopens_each_held_answer() -> None:
    review = _bounded()
    run = _answered(review)
    k1 = review.ledger.state(SCOPE).current["K1"]
    [cause] = run.record(
        run.answer(ly.Assessment("K1", ["U1"], conclusion="changed", supersedes=k1))
    ).accepted
    held = review.ledger.state(SCOPE).held["K1"].assessment
    kept = run.review_impact(cause, ("K1",), (), "K1 is the answer that changed; it stands")
    state = review.ledger.state(SCOPE)
    assert state.current == {"K1": held} and not state.held and kept.derived == ()
    assert run.explain("K1").status is Status.CURRENT
    # Another change past the bound (K2 now relies on the kept answer), then a review that
    # reopens.
    run.record(run.answer(ly.Assessment("K2", ["U2", "U3a"], upstream=[held])))
    run.record_delivery(["U1"])
    [again] = run.record(
        run.answer(ly.Assessment("K1", ["U1"], conclusion="third", supersedes=held))
    ).accepted
    receipt = run.review_impact(again, (), ("K1",), "cannot vouch for it")
    reopened = review.ledger.state(SCOPE).reopened["K1"]
    assert reopened.codes == (ReopenCode.IMPACT_BOUND,)
    assert len(receipt.derived) == 1  # a dependency.changed for the reopened answer
    assert review.ledger.verify(SCOPE).level == "local"
    review.close()


def test_a_later_change_to_a_held_question_reopens_it() -> None:
    from lacunary.application import Ledger
    from lacunary.sdk import Mode, Review
    from lacunary.stores import SqliteStore

    review = Review(
        Ledger(SqliteStore(":memory:"), policy=Policy(max_impact=0)),
        Mode.OBSERVE,
        None,
        counter_ids(),
    )
    run = review.session(SCOPE, actor="reviewer").__enter__()
    run.publish(S1, "S1")
    run.record_delivery(["U1", "U2", "U3a"])
    run.record_assessment("K1", ["U1"])
    run.record_assessment("K2", ["U2", "U3a"])  # independent of K1
    k1 = review.ledger.state(SCOPE).current["K1"]
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="changed", supersedes=k1)))
    state = review.ledger.state(SCOPE)
    assert state.held.keys() == {"K1", "K2"}  # a bound of zero: every answer is held
    assert restore(snapshot(state)).held == state.held  # holds survive a checkpoint
    run.publish(S2, "S2")  # the amendment changes K2's required units
    state = review.ledger.state(SCOPE)
    assert state.held.keys() == {"K1"}
    assert state.reopened["K2"].codes == (ReopenCode.DEPENDENCY_CHANGED,)
    review.close()


def test_cache_hits_are_recorded_and_deliver_nothing(review: ly.Review) -> None:
    @review.retrieve(refs=lambda r: r["refs"], cache=lambda r: r.get("cache"))
    def search() -> dict[str, Any]:
        return {"refs": ["U1"], "cache": "semantic-cache v7"}

    @review.submit(receipt=lambda call: ly.Handoff(full=["U1"], cache="answer-cache v2"))
    def ask() -> str:
        return "cached answer"

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        search()
        ask()
    state = review.ledger.state(SCOPE)
    retrieval = next(f for f in state.seen.values() if isinstance(f, RetrievalRecorded))
    assert retrieval.cache == "semantic-cache v7"
    assert state.delivered == set() and review.health.cache_hits == 2


def test_a_client_claim_is_kept_but_never_credited(review: ly.Review) -> None:
    @review.submit(receipt=lambda call: ly.Handoff(full=["U1"], claimed=True))
    def client_says_it_read() -> str:
        return "ok"

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        client_says_it_read()
        summary = run.coverage()
        with pytest.raises(Rejected):
            run.record_assessment("K1", ["U1"])
    assert summary.delivered.count.as_pair() == [0, 3] and summary.claimed == 1


def test_failed_source_checks_freeze_activation(review: ly.Review) -> None:
    import dataclasses

    failing = dataclasses.replace(
        S1, checks=(SourceCheck("duplicate detection", False, 50, "4 near-duplicates"),)
    )
    passing = dataclasses.replace(S1, checks=(SourceCheck("split quality", True, 50),))
    with review.session(SCOPE, actor="a") as run:
        with pytest.raises(Rejected) as frozen:
            run.publish(failing, "S1")
        assert frozen.value.code is ErrorCode.CHECKS_FAILED
        run.publish(passing, "S1")
        change = review.ledger.state(SCOPE).transition
    assert change is not None and (change.unit_weight_after, change.question_weight_after) == (
        10,
        10,
    )


def _amendment_delta() -> ManifestDelta:
    k2 = next(q for q in S1.questions if q.key == "K2")
    return ManifestDelta(
        upsert_documents=(ly.Document("D2", "b", ly.ParseState.PARSED),),
        remove_units=("U3a",),
        upsert_units=(Unit("U3b", "D2", "b", 5),),
        upsert_questions=(Question(**{**_fields(k2), "requires": ("U2", "U3b")}),),
    )


def _fields(q: Question) -> dict[str, Any]:
    import dataclasses

    return {f.name: getattr(q, f.name) for f in dataclasses.fields(q)}


def test_worked_case_amendment_as_a_delta_reaches_the_same_state(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_retrieval(["U1", "U2", "U3a"])
        run.record_delivery(["U1", "U2"], ["U3a"])
        run.record_assessment("K1", ["U1"])
        run.record_delivery(["U3a"])
        run.record_assessment("K2", ["U2", "U3a"])
        run.revise(_amendment_delta(), "S2")
    state = review.ledger.state(SCOPE)
    after = project(state)
    expected = copy.deepcopy(EXPECTED[6])
    assert {**after, "seq": None, "current": sorted(after["current"])} == {
        **expected,
        "seq": None,
        "current": sorted(expected["current"]),
    }
    assert state.manifest is not None and state.manifest.units[0] is S1.units[0]  # shared
    delta_fact = list(state.seen.values())[-1]
    validate_record(encode_fact(delta_fact))
    first = next(iter(state.seen.values()))
    assert len(str(encode_fact(delta_fact))) < len(str(encode_fact(first)))


@pytest.mark.parametrize(
    ("delta", "code"),
    [
        (ManifestDelta(remove_units=("U9",)), ErrorCode.INVALID_MANIFEST),
        (ManifestDelta(remove_documents=("D2",)), ErrorCode.BAD_REVISION),
    ],
)
def test_deltas_must_resolve_against_the_base(
    review: ly.Review, delta: ManifestDelta, code: ErrorCode
) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        with pytest.raises(Rejected) as rejected:
            run.revise(delta, "S2")
    assert rejected.value.code is code


def test_new_state_survives_checkpoints_and_validates(review: ly.Review) -> None:
    run = _answered(review)
    run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="no consent needed")))
    state = review.ledger.state(SCOPE)
    assert restore(snapshot(state)) == state
    for fact in state.seen.values():
        validate_record(encode_fact(fact))


def test_latest_delivery_index_matches_a_scan() -> None:
    from lacunary.engine import latest_delivery
    from tests.support import run as replay_state

    state = replay_state(EVENTS)
    for unit in state.units:
        scanned = next(
            (eid for eid, full in reversed(state.deliveries.items()) if unit in full), None
        )
        assert latest_delivery(state, unit) == scanned
