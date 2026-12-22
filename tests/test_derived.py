"""Derived facts: `assessment.superseded` and `dependency.changed` (fact catalog, gate B).

The ledger writes them in the same command as their cause; clients cannot submit them; replay
accepts them only if the engine derives the same thing."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

import lacunary as ly
from lacunary.adapters.contract import validate_record
from lacunary.application import Ledger
from lacunary.domain import (
    DERIVED,
    AssessmentSuperseded,
    DependencyChanged,
    ErrorCode,
    Provenance,
    Rejected,
    SupersessionOutcome,
)
from lacunary.domain.codec import decode_fact, encode_fact
from lacunary.engine import ReviewState, apply_batch
from lacunary.stores import SqliteStore
from tests.test_sdk import S1, S2, SCOPE, counter_ids


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def derived(review: ly.Review) -> list[Any]:
    return [f for f in review.ledger.facts(SCOPE) if isinstance(f, DERIVED)]


def answered(run: ly.Session) -> None:
    run.publish(S1, "S1")
    run.record_delivery(["U1", "U2", "U3a"])
    run.record_assessment("K1", ["U1"])  # A1


def test_explicit_supersession_is_recorded_with_its_cause(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        receipt = run.record(run.answer(ly.Assessment("K1", ["U1"], supersedes="A1")))
    [event] = derived(review)
    assert isinstance(event, AssessmentSuperseded)
    assert (event.question, event.prior, event.by) == ("K1", "A1", "A2")
    assert event.outcome is SupersessionOutcome.SUPERSEDED
    assert event.cause == receipt.accepted[0] and receipt.derived == (event.event_id,)
    assert event.seq == receipt.head  # written after the command's own facts
    assert event.path == ("K1 re-answered: A1 superseded by A2",)


def test_agreement_conflict_and_adjudication(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        run.record_assessment("K1", ["U1"])  # A2 agrees with A1
        run.record(run.answer(ly.Assessment("K1", ["U1"], conclusion="other")))  # A3 disagrees
        run.adjudicate("K1", "A3", "the reviewer read U1 again")
    outcomes = [(e.prior, e.by, e.outcome) for e in derived(review)]
    assert outcomes == [
        ("A1", "A2", SupersessionOutcome.REPLACED),
        ("A2", "A3", SupersessionOutcome.CONFLICT),
        ("A2", "A3", SupersessionOutcome.ADJUDICATED),
    ]


def test_a_changed_source_reopens_with_an_explanation_chain(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        run.record_assessment("K2", ["U2", "U3a"])  # A2
        receipt = run.publish(S2, "S2")
    [event] = derived(review)
    assert isinstance(event, DependencyChanged)
    assert (event.question, event.prior, event.codes) == ("K2", "A2", ("DEPENDENCY_CHANGED",))
    assert (event.from_snapshot, event.to_snapshot) == ("S1", "S2")
    assert (event.removed_units, event.added_units) == (("U3a",), ("U3b",))
    assert event.path[-1] == "K2 reopened: DEPENDENCY_CHANGED" and len(event.path) == 2
    assert receipt.derived == (event.event_id,)


def test_clients_cannot_submit_derived_facts(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        run.record(run.answer(ly.Assessment("K1", ["U1"], supersedes="A1")))
    [event] = derived(review)
    with pytest.raises(Rejected) as refused:
        review.ledger.submit(SCOPE, "forged", [replace(event, event_id="x1", seq=0)])
    assert refused.value.code is ErrorCode.DERIVED_FACT


def test_replay_checks_derived_facts_in_any_batching(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        run.record_assessment("K2", ["U2", "U3a"])
        run.publish(S2, "S2")
        run.record(run.answer(ly.Assessment("K1", ["U1"], supersedes="A1")))
    facts = review.ledger.facts(SCOPE)
    whole = review.ledger.state(SCOPE)
    one_by_one = ReviewState(scope=SCOPE)
    for fact in facts:
        one_by_one = apply_batch(one_by_one, [fact]).state
    assert one_by_one == whole and one_by_one.consequences == {}  # every one was recorded

    [superseded] = [f for f in facts if isinstance(f, AssessmentSuperseded)]
    forged = [replace(superseded, by="A9") if f is superseded else f for f in facts]
    with pytest.raises(Rejected) as refused:
        apply_batch(ReviewState(scope=SCOPE), forged)
    assert refused.value.code is ErrorCode.DERIVED_MISMATCH


def test_verification_reports_a_forged_derived_fact(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "review.db")
    review = ly.configure(f"sqlite:///{tmp_path / 'review.db'}", ids=counter_ids())
    with review.session(SCOPE, actor="a") as run:
        answered(run)
    review.close()
    ledger = Ledger(store)
    head = ledger.state(SCOPE).head
    fake = AssessmentSuperseded(
        event_id="d-forged",
        scope=SCOPE,
        snapshot="S1",
        seq=head + 1,
        cause="E1",
        question="K1",
        prior="A1",
        by="A1",
        outcome=SupersessionOutcome.SUPERSEDED,
        path=("never happened",),
    )
    with store.write(SCOPE) as writer:  # as an operator writing past the engine could
        writer.append([fake], "forged", "2026-12-22T00:00:00+00:00", Provenance())
    result = Ledger(store).verify(SCOPE)
    assert result.level == "failed"
    assert any("replay refused d-forged" in p for p in result.problems)
    store.close()


def test_derived_facts_meet_the_contract_and_round_trip(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        answered(run)
        run.record_assessment("K2", ["U2", "U3a"])
        run.publish(S2, "S2")
        run.record(run.answer(ly.Assessment("K1", ["U1"], supersedes="A1")))
    events = derived(review)
    assert {type(e) for e in events} == {AssessmentSuperseded, DependencyChanged}
    for event in events:
        record = {**encode_fact(event), "family_version": "1.0"}
        validate_record(record)
        assert decode_fact(record) == event
    assert ly.versions()["event_families"]["dependency.changed"] == "1.0"
