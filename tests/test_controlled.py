"""Controlled mode: durable intent before dispatch, atomic end markers, reconciliation."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

import lacunary as ly
from lacunary.adapters.interchange import project
from lacunary.application import Ledger, build_report, render_markdown
from lacunary.domain import CallEnded, CallStarted, CallStatus, ErrorCode, Rejected
from lacunary.engine import ReviewState, apply_batch
from lacunary.sdk.review import Review
from lacunary.stores import Busy
from tests.support import EVENTS, EXPECTED, decode
from tests.test_sdk import S1, S2, SCOPE, Host, counter_ids


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", mode="controlled", ids=counter_ids())
    yield handle
    handle.close()


def _calls(review: ly.Review) -> list[Any]:
    return [f for f in review.ledger.facts(SCOPE) if isinstance(f, CallStarted | CallEnded)]


def test_worked_case_under_control_reaches_the_same_answers(review: ly.Review) -> None:
    host = Host(review)

    async def run_review() -> None:
        async with review.session(SCOPE, actor="reviewer") as run:
            await run.publish(S1, "S1")
            await host.search("change of control")
            await host.ask({"full": ["U1", "U2"], "partial": ["U3a"]})
            await host.assess("K1", ["U1"])
            await host.ask({"full": ["U3a"]})
            await host.assess("K2", ["U2", "U3a"])
            await run.publish(S2, "S2")
            await host.ask({"full": ["U3b"]})
            await host.assess("K2", ["U2", "U3b"])

    asyncio.run(run_review())
    final = project(review.ledger.state(SCOPE))
    assert {**final, "seq": None} == {**EXPECTED[-1], "seq": None}
    calls = _calls(review)
    assert len(calls) == 14 and not review.ledger.state(SCOPE).open_calls
    assert all(c.status is CallStatus.OK for c in calls if isinstance(c, CallEnded))


def test_intent_is_durable_before_the_host_runs(review: ly.Review) -> None:
    seen: list[tuple[str, ...]] = []

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        open_calls = review.ledger.state(SCOPE).open_calls.values()
        seen.append(tuple(c.operation for c in open_calls))
        return ["U1"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        search()
    assert seen == [("retrieve",)]
    assert not review.ledger.state(SCOPE).open_calls


def test_unrecordable_intent_stops_the_call(
    review: ly.Review, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        ran.append("ran")
        return []

    with review.session(SCOPE, actor="a"):

        def unavailable(*args: object, **kwargs: object) -> None:
            raise Busy("database is locked")

        monkeypatch.setattr(Ledger, "submit", unavailable)
        with pytest.raises(ly.CaptureError) as refused:
            search()
    assert (refused.value.code, ran) == ("INTENT_NOT_RECORDED", [])


def test_host_error_ends_the_call_and_passes_through(review: ly.Review) -> None:
    error = TimeoutError("index timed out")

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        raise error

    with review.session(SCOPE, actor="a"), pytest.raises(TimeoutError) as raised:
        search()
    assert raised.value is error
    _, ended = _calls(review)
    assert isinstance(ended, CallEnded)
    assert (ended.status, ended.error_class) == (CallStatus.ERROR, "TimeoutError")


def test_cancellation_is_recorded_as_cancelled(review: ly.Review) -> None:
    @review.retrieve(refs=lambda rows: rows)
    async def search() -> list[str]:
        await asyncio.sleep(10)
        return []

    async def cancel_midway() -> None:
        async with review.session(SCOPE, actor="a"):
            task = asyncio.create_task(search())
            await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(cancel_midway())
    ended = _calls(review)[-1]
    assert isinstance(ended, CallEnded) and ended.status is CallStatus.CANCELLED


def test_crash_after_dispatch_leaves_a_visible_unresolved_intent(
    review: ly.Review, monkeypatch: pytest.MonkeyPatch
) -> None:
    @review.submit(receipt=lambda call: ly.Handoff(full=["U1"]))
    def ask(request: str) -> str:
        return "sent"

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        with monkeypatch.context() as patch:
            patch.setattr(Review, "_finish", lambda *args: None)  # the process dies here
            ask("request")
        [pending] = run.unresolved()
        assert pending.operation == "submit"
        report = run.report()
        assert report["unresolved_calls"][0]["call_id"] == pending.call_id
        assert "have no recorded outcome" in " ".join(report["limitations"])
        assert "outcome unknown" in render_markdown(report)
        assert run.coverage().delivered.count.as_pair() == [0, 3]
        run.reconcile(pending.call_id)
        assert run.unresolved() == ()
    ended = _calls(review)[-1]
    assert isinstance(ended, CallEnded) and ended.status is CallStatus.UNKNOWN


def test_evidence_that_cannot_be_recorded_earns_nothing(review: ly.Review) -> None:
    @review.analyze(result=lambda answer: ly.Assessment("K1", ["U1"]))
    def assess() -> str:
        return "answer"

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        with pytest.raises(ly.CaptureError) as refused:
            assess()
    assert refused.value.code == "INVALID_EVIDENCE"
    ended = _calls(review)[-1]
    assert isinstance(ended, CallEnded) and ended.status is CallStatus.UNKNOWN
    assert review.ledger.state(SCOPE).current == {}
    assert review.ledger.state(SCOPE).open_calls == {}


def test_nested_calls_keep_their_parent(review: ly.Review) -> None:
    @review.submit(receipt=lambda call: ly.Handoff(full=["U1"]))
    def ask(request: str) -> str:
        return "sent"

    @review.analyze(result=lambda answer: ly.Assessment("K1", ["U1"]))
    def assess() -> str:
        return ask("request")

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        assess()
    starts = {c.operation: c for c in _calls(review) if isinstance(c, CallStarted)}
    assert starts["submit"].parent == starts["analyze"].call_id
    assert starts["analyze"].parent is None
    assert review.ledger.state(SCOPE).current == {"K1": "A1"}


def test_engine_checks_call_identity_and_allows_late_ends() -> None:
    manifest = replace(decode(EVENTS[0]), seq=1)
    start = CallStarted(
        event_id="C1",
        scope=manifest.scope,
        snapshot="S1",
        seq=2,
        call_id="x",
        operation="a",
        target="f",
    )
    republish = replace(decode(EVENTS[6]), seq=3, event_id="E-S2")
    late_end = CallEnded(
        event_id="C2", scope=manifest.scope, snapshot="S1", seq=4, call_id="x", status=CallStatus.OK
    )
    state = apply_batch(ReviewState(), [manifest, start, republish, late_end]).state
    assert state.open_calls == {}
    with pytest.raises(Rejected) as unknown:
        apply_batch(state, [replace(late_end, event_id="C3", seq=5)])
    assert unknown.value.code is ErrorCode.UNKNOWN_CALL
    with pytest.raises(Rejected) as duplicate:
        apply_batch(state, [replace(start, event_id="C4", seq=5)])
    assert duplicate.value.code is ErrorCode.DUPLICATE_CALL


def test_report_from_a_clean_controlled_run_has_no_call_caveat(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
    report = build_report(review.ledger.state(SCOPE), review.ledger.verify(SCOPE))
    assert report["unresolved_calls"] == []
    assert not any("controlled calls" in item for item in report["limitations"])
