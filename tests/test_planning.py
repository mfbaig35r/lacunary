"""The manual planning loop and the report's basis (PLN-01, MET-04)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import lacunary as ly
from lacunary.adapters.contract import validate_record
from lacunary.domain import PlanRecorded
from lacunary.domain.codec import encode_fact
from lacunary.engine import restore, snapshot
from tests.test_sdk import S1, S2, SCOPE, counter_ids


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def _after_amendment(run: ly.Session) -> None:
    run.publish(S1, "S1")
    run.record_delivery(["U1", "U2", "U3a"])
    run.record_assessment("K1", ["U1"])
    run.record_assessment("K2", ["U2", "U3a"])
    run.publish(S2, "S2")


def _execute(run: ly.Session, gap: ly.domain.Gap) -> None:
    if gap.missing_units:
        run.record_delivery(gap.missing_units)
    else:
        run.record_assessment(gap.question, gap.reusable_units)


def test_loop_runs_until_only_blocked_work_remains(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        _after_amendment(run)
        start = review.ledger.state(SCOPE).head
        loop = run.plan()
        for gap in loop:
            _execute(run, gap)
    record = review.ledger.state(SCOPE).last_plan
    assert record is not None
    assert (record.started_seq, record.gaps, record.steps) == (start, ("K2", "K2"), 2)
    assert (record.stop_reason, record.policy) == ("ONLY_BLOCKED_WORK", "policy/1")
    assert loop.stop_reason == "ONLY_BLOCKED_WORK"


def test_a_gap_that_returns_with_nothing_recorded_stops_the_loop(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        _after_amendment(run)
        loop = run.plan()
        for _gap in loop:
            pass  # the host declines to act
    assert loop.stop_reason == "NO_PROGRESS on K2"
    assert loop.visited == ["K2"]


def test_step_limit_and_host_exit_are_recorded(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        _after_amendment(run)
        limited = run.plan(max_steps=1)
        for gap in limited:
            _execute(run, gap)
        assert limited.stop_reason == "MAX_STEPS"
        broken = run.plan()
        for _gap in broken:
            break
        assert broken.stop_reason == "HOST_STOPPED"
    plans = [f for f in review.ledger.facts(SCOPE) if isinstance(f, PlanRecorded)]
    assert [p.stop_reason for p in plans] == ["MAX_STEPS", "HOST_STOPPED"]
    with pytest.raises(ValueError):
        run.plan(max_steps=0)


def test_plans_validate_survive_checkpoints_and_reach_the_report(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        _after_amendment(run)
        for gap in run.plan():
            _execute(run, gap)
        report = run.report()
        text = run.report_markdown()
    state = review.ledger.state(SCOPE)
    assert state.last_plan is not None
    validate_record(encode_fact(state.last_plan))
    assert restore(snapshot(state)) == state
    assert report["last_plan"]["stop_reason"] == "ONLY_BLOCKED_WORK"
    assert "Last planning loop: 2 steps from sequence" in text


def test_report_states_its_basis(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        _after_amendment(run)
        report = run.report()
        text = run.report_markdown()
    basis = report["basis"]
    assert {k: basis[k] for k in ("policy", "metrics", "boundary", "actors")} == {
        "policy": "policy/1",
        "metrics": "metrics/1",
        "boundary": "model",
        "actors": "all actors",
    }
    assert (basis["blocked"], basis["stale"]) == (1, 1)
    assert basis["generated_at"] is not None
    assert "Policy policy/1, metrics/1, delivery at the model boundary, all actors" in text
