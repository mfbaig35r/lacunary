"""SDK depth: context tokens, selectors, bounds, nesting, iterators, retries, run markers, host
markers, health and telemetry (SDK-03, DEC-01, DEC-03, MOD-04, TXN-03, OPS-01, OPS-02, T12)."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import lacunary as ly
from lacunary.application import Ledger
from lacunary.domain import (
    CallEnded,
    CallStarted,
    CaptureDegraded,
    RetrievalRecorded,
    RunEnded,
    RunStarted,
)
from tests.test_sdk import S1, SCOPE, counter_ids


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def facts(review: ly.Review, kind: type) -> list[Any]:
    return [f for f in review.ledger.facts(SCOPE) if isinstance(f, kind)]


@dataclass
class Row:
    source_ref: str


def test_attribute_and_key_selectors(review: ly.Review) -> None:
    @review.retrieve(refs=ly.attr("source_ref"))
    def by_attribute() -> list[Row]:
        return [Row("U1"), Row("U2")]

    @review.retrieve(refs=ly.key("id"))
    def by_key() -> list[dict[str, str]]:
        return [{"id": "U3a", "text": "never stored"}]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        by_attribute()
        by_key()
    assert review.ledger.state(SCOPE).retrieved == {"U1", "U2", "U3a"}


def test_observations_are_bounded_and_say_so() -> None:
    review = ly.configure("sqlite:///:memory:", max_items=2)

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U1", "U2", "U3a"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        search()
    [retrieval] = facts(review, RetrievalRecorded)
    assert retrieval.refs == ("U1", "U2")
    [marker] = facts(review, CaptureDegraded)
    assert marker.reason == "capture bounded: kept 2 of 3 references"
    review.close()


def test_instrumenting_twice_wraps_once(review: ly.Review) -> None:
    def search() -> list[str]:
        return ["U1"]

    once = review.retrieve(refs=lambda r: r)(search)
    twice = review.retrieve(refs=lambda r: r)(once)
    assert twice is once
    assert review.health.duplicate_instrumentation == 1


def test_nested_instrumentation_keeps_the_innermost_observation(review: ly.Review) -> None:
    @review.retrieve(refs=lambda rows: rows)
    def framework_search() -> list[str]:
        return ["U1", "U2"]

    @review.retrieve(refs=lambda rows: [*rows, "U3a"])  # a manual wrapper that over-reports
    def host_search() -> list[str]:
        return framework_search()

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        host_search()
    [retrieval] = facts(review, RetrievalRecorded)
    assert retrieval.refs == ("U1", "U2")
    inner, outer = facts(review, CallStarted)  # observe mode commits in finish order
    assert outer.parent is None and inner.parent == outer.call_id
    assert review.health.nested_deduplicated == 1


def test_nested_calls_link_parent_and_root(review: ly.Review) -> None:
    @review.submit(receipt=lambda call: ly.Handoff(full=["U1"]))
    def ask() -> str:
        return "sent"

    @review.analyze(result=lambda answer: ly.Assessment("K1", ["U1"]))
    def assess() -> str:
        return ask()

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        assess()
    starts = {s.operation: s for s in facts(review, CallStarted)}
    assert starts["submit"].parent == starts["analyze"].call_id
    assert starts["submit"].root == starts["analyze"].call_id


def test_t12_iterators_record_what_was_consumed(review: ly.Review) -> None:
    @review.retrieve(refs=ly.attr("source_ref"))
    def stream() -> Iterator[Row]:
        yield from [Row("U1"), Row("U2"), Row("U3a")]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        for i, _row in enumerate(stream()):
            if i == 1:
                break
        assert list(stream()) == [Row("U1"), Row("U2"), Row("U3a")]
    first, second = facts(review, RetrievalRecorded)
    assert (first.refs, second.refs) == (("U1", "U2"), ("U1", "U2", "U3a"))
    assert [e.status for e in facts(review, CallEnded)] == ["abandoned", "ok"]


def test_t12_async_iterators_cancellation_errors_and_isolation(review: ly.Review) -> None:
    other = ly.Scope("demo", "synthetic", "other")
    error = RuntimeError("index went away")

    @review.retrieve(refs=ly.attr("source_ref"))
    async def stream(refs: list[str], fail_after: int | None = None) -> AsyncIterator[Row]:
        for i, ref in enumerate(refs):
            if fail_after is not None and i == fail_after:
                raise error
            await asyncio.sleep(0)
            yield Row(ref)

    async def consume(scope: ly.Scope, refs: list[str], stop: int) -> None:
        async with review.session(scope, actor=scope.collection) as run:
            await run.publish(S1, "S1")
            count = 0
            async for _row in stream(refs):
                count += 1
                if count == stop:
                    break

    async def failing() -> None:
        async with review.session(SCOPE, actor="a"):
            async for _row in stream(["U1", "U2"], fail_after=1):
                pass

    async def both() -> None:
        await asyncio.gather(consume(SCOPE, ["U1", "U2", "U3a"], 3), consume(other, ["U3a"], 1))

    asyncio.run(both())
    with pytest.raises(RuntimeError) as raised:
        asyncio.run(failing())
    assert raised.value is error
    assert review.ledger.state(SCOPE).retrieved == {"U1", "U2", "U3a"}
    assert review.ledger.state(other).retrieved == {"U3a"}
    assert "error" in [e.status for e in facts(review, CallEnded)]  # the failure stays visible


def test_retries_share_a_logical_call_and_credit_once(review: ly.Review) -> None:
    attempts: list[int] = []

    @review.retrieve(refs=lambda rows: rows)
    def flaky() -> list[str]:
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError("first attempt times out")
        return ["U1"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        assert review.retrying(flaky, attempts=3)() == ["U1"]
    starts = facts(review, CallStarted)
    assert [s.attempt for s in starts] == [1, 2]
    assert starts[0].logical == starts[1].logical is not None
    assert [e.status for e in facts(review, CallEnded)] == ["error", "ok"]
    assert review.ledger.state(SCOPE).retrieved == {"U1"}
    assert review.health.retried == 1 and review.health_report(SCOPE)["capture"]["retried"] == 1


def test_context_tokens_carry_a_session_across_threads(review: ly.Review) -> None:
    @review.retrieve(refs=lambda rows: rows)
    def search(refs: list[str]) -> list[str]:
        return refs

    @review.analyze(result=lambda _: None)
    def plan() -> str:
        token = run.token()
        worker = threading.Thread(target=lambda: _in_thread(review, token, search))
        worker.start()
        worker.join()
        return "done"

    with review.session(SCOPE, actor="lead", run_id="run-1") as run:
        run.publish(S1, "S1")
        plan()
    planner = next(s for s in facts(review, CallStarted) if s.operation == "analyze")
    child = next(s for s in facts(review, CallStarted) if s.operation == "retrieve")
    assert (child.parent, child.root) == (planner.call_id, planner.call_id)
    assert review.ledger.state(SCOPE).retrieved == {"U2"}
    assert len(facts(review, RunStarted)) == 1 and len(facts(review, RunEnded)) == 1


def _in_thread(review: ly.Review, token: str, search: Any) -> None:
    with review.attach(token, scope=SCOPE) as attached:
        assert attached.run_id == "run-1" and attached.actor == "lead"
        search(["U2"])


def test_forged_expired_and_misplaced_tokens_are_refused(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 22, tzinfo=UTC)]
    review = ly.configure(f"sqlite:///{tmp_path / 'r.db'}", clock=lambda: now[0])
    with review.session(SCOPE, actor="a") as run:
        token = run.token(ttl=timedelta(minutes=1))
    with pytest.raises(ly.ContextError, match="genuine"):
        review.attach(token[:-2] + "00")
    with pytest.raises(ly.ContextError, match="another scope"):
        review.attach(token, scope=ly.Scope("x", "y", "z"))
    second = ly.configure(f"sqlite:///{tmp_path / 'r.db'}", clock=lambda: now[0])
    with second.attach(token) as attached:  # another process on the same store
        assert attached.actor == "a"
    now[0] += timedelta(minutes=2)
    with pytest.raises(ly.ContextError, match="expired"):
        review.attach(token)
    review.close()
    second.close()


def test_runs_have_start_and_end_markers(review: ly.Review) -> None:
    with review.session(SCOPE, actor="reader"):
        pass  # read-only: nothing written
    assert facts(review, RunStarted) == []
    with review.session(SCOPE, actor="writer", run_id="run-w") as run:
        run.publish(S1, "S1")
    with pytest.raises(ZeroDivisionError), review.session(SCOPE, actor="w", run_id="run-x") as run:
        run.record_retrieval(["U1"])
        raise ZeroDivisionError
    started = facts(review, RunStarted)
    assert [s.run_id for s in started] == ["run-w", "run-x"]
    assert started[0].config_digest == review.config_digest
    assert [(e.run_id, e.status) for e in facts(review, RunEnded)] == [
        ("run-w", "complete"),
        ("run-x", "error"),
    ]
    assert review.ledger.state(SCOPE).open_runs == {}


def test_pending_intents_are_reported_at_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    review = ly.configure("sqlite:///:memory:", mode="controlled")

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U1"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        monkeypatch.setattr(type(review), "_finish", lambda *args, **kwargs: None)
        search()
    [ended] = facts(review, RunEnded)
    assert ended.pending == 1 and review.health.pending_at_exit == 1
    review.close()


def test_host_markers_catch_what_the_ledger_cannot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "review.db"
    review = ly.configure(f"sqlite:///{db}")

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U1"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        real_submit = Ledger.submit

        def broken(*args: Any, **kwargs: Any) -> Any:
            raise OSError("disk full")

        monkeypatch.setattr(Ledger, "submit", broken)
        assert search() == ["U1"]  # the host carries on
        monkeypatch.setattr(Ledger, "submit", real_submit)
    assert review.health.capture_unknown
    assert len(review.pending_host_markers()) == 1
    review.close()

    reopened = ly.configure(f"sqlite:///{db}")
    assert reopened.health.capture_unknown  # carried across a restart
    assert reopened.health_report(SCOPE)["capture_health"] == "unknown"
    assert reopened.reconcile_host_markers() == 1
    assert not reopened.health.capture_unknown and reopened.pending_host_markers() == []
    [marker] = [f for f in reopened.ledger.facts(SCOPE) if isinstance(f, CaptureDegraded)]
    assert marker.reason.startswith("recovered host marker: OSError")
    reopened.close()


def test_health_report_works_without_the_store(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_retrieval(["U1"])
    report = review.health_report(SCOPE)
    assert report["capture"]["accepted"] > 0 and report["ledger"]["projection_lag"] == 0
    assert set(report["ledger"]) >= {
        "unconfirmed_deliveries",
        "unknown_mappings",
        "stale_snapshot_rejections",
        "unresolved_intents",
        "incomplete_runs",
        "replay_errors",
        "backlog_age_ms",
    }
    review.ledger.close()
    broken = review.health_report(SCOPE)
    assert broken["ledger"].startswith("unavailable") and broken["capture_health"] == "unknown"
    assert broken["capture"]["accepted"] == report["capture"]["accepted"]


def test_telemetry_separates_metrics_from_diagnostics(caplog: pytest.LogCaptureFixture) -> None:
    review = ly.configure("sqlite:///:memory:", telemetry=ly.ConsoleTelemetry())

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U99"]

    with (
        caplog.at_level(logging.DEBUG, logger="lacunary.telemetry"),
        review.session(SCOPE, actor="a") as run,
    ):
        run.publish(S1, "S1")
        search()
    lines = [r.getMessage() for r in caplog.records if r.name == "lacunary.telemetry"]
    assert any(line.startswith("metric lacunary.capture.accepted=") for line in lines)
    assert any(line.startswith("diagnostic capture.problem") for line in lines)
    assert not any("U99" in line for line in lines if line.startswith("metric"))
    assert ly.sdk.current_trace() == (None, None)  # no OpenTelemetry span in this process
    review.close()


def test_sync_and_async_sessions_offer_the_same_surface() -> None:
    names = ["record", "coverage", "gaps", "explain", "history", "next_action", "report", "token"]
    for name in names:
        assert hasattr(ly.Session, name) and hasattr(ly.AsyncSession, name)
