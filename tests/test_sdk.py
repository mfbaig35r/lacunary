"""The embedded SDK: decorators, sessions, capture modes and the direct recording API."""

from __future__ import annotations

import asyncio
import inspect
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

import lacunary as ly
from lacunary.domain import (
    DERIVED,
    AssessmentRecorded,
    CallEnded,
    CallStarted,
    DependencyChanged,
    ErrorCode,
    Rejected,
    RunEnded,
    RunStarted,
    Status,
)
from lacunary.engine import summarize
from lacunary.stores import SqliteStore
from lacunary.stores.sqlite import _MIGRATIONS
from tests.support import EVENTS, decode

SCOPE = ly.Scope("demo", "synthetic", "portfolio")
S1 = ly.decode_manifest(EVENTS[0]["payload"])
S2 = ly.decode_manifest(EVENTS[6]["payload"])


def counter_ids() -> Callable[[str], str]:
    counts: Counter[str] = Counter()
    prefix = {
        "event": "E",
        "assessment": "A",
        "command": "C",
        "run": "R",
        "call": "X",
        "marker": "N",
        "logical": "L",
    }

    def ids(kind: str) -> str:
        counts[kind] += 1
        return f"{prefix[kind]}{counts[kind]}"

    return ids


MARKERS = (CallStarted, CallEnded, RunStarted, RunEnded, *DERIVED)


def _without_session_context(facts: list[Any]) -> list[Any]:
    """What the fixture records, from what the SDK records: run and call markers set aside,
    positions ignored, and the session's actor, role and run cleared from answers."""
    kept = [replace(f, seq=0) for f in facts if not isinstance(f, MARKERS)]
    return [
        replace(f, actor=None, role=None, run_id=None) if isinstance(f, AssessmentRecorded) else f
        for f in kept
    ]


def _fixture() -> list[Any]:
    return [replace(decode(e), seq=0) for e in EVENTS]


@dataclass
class Row:
    source_ref: str
    text: str = "..."


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


class Host:
    """A toy pipeline: an index, a model client and an answer parser, instrumented by decorators
    without touching their bodies."""

    def __init__(self, review: ly.Review) -> None:
        self.rows = [Row("U1"), Row("U2"), Row("U3a")]
        self.sent: list[dict[str, Any]] = []

        @review.retrieve(refs=lambda rows: [row.source_ref for row in rows])
        async def search(query: str) -> list[Row]:
            """Search the existing index."""
            return self.rows

        @review.submit(receipt=lambda call: ly.Handoff(**call.args[0]))
        async def ask(request: dict[str, Any]) -> str:
            self.sent.append(request)
            return "model output"

        @review.analyze(result=lambda answer: ly.Assessment(answer["key"], answer["cites"]))
        async def assess(key: str, cites: list[str]) -> dict[str, Any]:
            return {"key": key, "cites": cites}

        self.search, self.ask, self.assess = search, ask, assess


def test_decorated_pipeline_records_exactly_the_fixture(review: ly.Review) -> None:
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
    assert _without_session_context(review.ledger.facts(SCOPE)) == _fixture()
    [changed] = [f for f in review.ledger.facts(SCOPE) if isinstance(f, DERIVED)]
    assert isinstance(changed, DependencyChanged)
    assert (changed.cause, changed.question, changed.prior) == ("E7", "K2", "A2")
    assert (changed.removed_units, changed.added_units) == (("U3a",), ("U3b",))
    recorded = [f for f in review.ledger.facts(SCOPE) if not isinstance(f, DERIVED)]
    assert review.health == ly.Health(accepted=len(recorded))  # derived facts are not observations


def test_direct_calls_record_the_same_facts_as_decorators(review: ly.Review) -> None:
    with review.session(SCOPE, actor="reviewer") as run:
        run.publish(S1, "S1")
        run.record_retrieval(["U1", "U2", "U3a"])
        run.record_delivery(["U1", "U2"], ["U3a"])
        run.record_assessment("K1", ["U1"])
        run.record_delivery(["U3a"])
        run.record_assessment("K2", ["U2", "U3a"])
        run.publish(S2, "S2")
        run.record_delivery(["U3b"])
        run.record_assessment("K2", ["U2", "U3b"])
    assert _without_session_context(review.ledger.facts(SCOPE)) == _fixture()


def test_t01_activity_before_inventory_then_a_gap_then_a_change(review: ly.Review) -> None:
    host = Host(review)

    async def first_contact() -> tuple[list[Row], dict[str, Any]]:
        async with review.session(SCOPE, actor="engineer") as run:
            rows = await host.search("assignment")
            return rows, await run.report()

    rows, report = asyncio.run(first_contact())
    assert rows is host.rows
    assert report["activity"]["retrievals"] == 1
    assert report["activity"]["calls_started"] == report["activity"]["calls_ended"] == 1
    assert report["unbound_refs"] == 3
    assert report["coverage"]["retrieved"]["count"]["percent"] is None
    assert report["coverage"]["retrieved"]["count"]["unavailable"] == "no inventory published"

    with review.session(SCOPE, actor="engineer") as run:
        run.publish(S1, "S1")
        gap = run.next_action().gap
        assert gap is not None and gap.question == "K2"
        assert run.coverage().retrieved.count.as_pair() == [0, 3]
        run.record_delivery(["U1", "U2", "U3a"])
        run.record_assessment("K2", ["U2", "U3a"])
        run.publish(S2, "S2")
        reopen = run.explain("K2").reopen
        assert reopen is not None
        assert (reopen.removed_units, reopen.added_units) == (("U3a",), ("U3b",))
        assert run.explain("K1").reopen is None  # never answered, so nothing to reopen
        assert run.explain("K1").status is Status.PARTIAL


def test_session_pins_the_current_snapshot_when_opened(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
    with review.session(SCOPE, actor="b") as later:
        assert later.snapshot == "S1"
        later.record_retrieval(["U1"])
    assert review.ledger.facts(SCOPE)[-1].snapshot == "S1"


def test_observe_mode_keeps_the_host_running_and_signals(review: ly.Review) -> None:
    signals: list[tuple[str, str]] = []
    handle = ly.configure("sqlite:///:memory:", on_health=lambda c, d: signals.append((c, d)))

    @handle.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U99"]

    with handle.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        assert search() == ["U99"]
    assert handle.health.rejected == 1
    assert signals and signals[0][0] == "UNKNOWN_UNIT"
    [marker] = handle.ledger.state(SCOPE).degraded.values()  # durable, for reconciliation
    assert marker.reason.startswith("UNKNOWN_UNIT")
    assert summarize(handle.ledger.state(SCOPE)).retrieved.count.as_pair() == [0, 3]
    handle.close()


def test_extractor_failure_is_counted_not_raised(review: ly.Review) -> None:
    @review.retrieve(refs=lambda rows: rows["missing"])
    def search() -> dict[str, Any]:
        return {}

    with review.session(SCOPE, actor="a"):
        assert search() == {}
    assert review.health.failed == 1
    assert review.health.last_problem is not None
    assert review.health.last_problem.startswith("KeyError")


def test_unknown_receipt_records_no_delivery(review: ly.Review) -> None:
    @review.submit(receipt=lambda call: None)
    def ask(request: str) -> str:
        return "ok"

    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        ask("anything")
    assert review.health.unknown_receipts == 1
    assert review.ledger.state(SCOPE).delivered == set()


def test_no_session_passes_through_in_observe_mode(review: ly.Review) -> None:
    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U1"]

    assert search() == ["U1"]
    assert review.health.no_session == 1


def test_controlled_mode_refuses_before_side_effects() -> None:
    handle = ly.configure("sqlite:///:memory:", mode="controlled")
    calls: list[str] = []

    @handle.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        calls.append("ran")
        return ["U99"]

    with pytest.raises(ly.CaptureError) as missing:
        search()
    assert (missing.value.code, calls) == ("NO_SESSION", [])
    with handle.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        with pytest.raises(ly.CaptureError) as rejected:
            search()
    assert rejected.value.code == "UNKNOWN_UNIT"
    handle.close()


def test_host_exceptions_pass_through_untouched(review: ly.Review) -> None:
    error = ValueError("index offline")

    @review.retrieve(refs=lambda rows: rows)
    async def search() -> list[str]:
        raise error

    async def call() -> None:
        async with review.session(SCOPE, actor="a"):
            await search()

    with pytest.raises(ValueError) as raised:
        asyncio.run(call())
    assert raised.value is error
    facts = review.ledger.facts(SCOPE)
    assert not [f for f in facts if not isinstance(f, MARKERS)]  # nothing observed or credited
    ended = [f for f in facts if isinstance(f, CallEnded)]
    assert [(e.status, e.error_class) for e in ended] == [("error", "ValueError")]  # visible


def test_decorators_preserve_signature_and_metadata(review: ly.Review) -> None:
    async def search(query: str, *, limit: int = 5) -> list[Row]:
        """Find rows."""
        return []

    wrapped = review.retrieve(refs=lambda rows: [])(search)
    assert wrapped.__name__ == "search" and wrapped.__doc__ == "Find rows."
    assert inspect.signature(wrapped) == inspect.signature(search)
    assert inspect.iscoroutinefunction(wrapped)
    assert wrapped.__wrapped__ is search  # type: ignore[attr-defined]


def test_handles_are_independent() -> None:
    a = ly.configure("sqlite:///:memory:")
    b = ly.configure("sqlite:///:memory:")

    @b.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return []

    with a.session(SCOPE, actor="a"):
        search()
    assert (a.health.no_session, b.health.no_session) == (0, 1)
    a.close()
    b.close()


def test_interleaved_async_sessions_keep_their_own_scope(review: ly.Review) -> None:
    other = ly.Scope("demo", "synthetic", "other")

    @review.retrieve(refs=lambda rows: rows)
    async def search(refs: list[str]) -> list[str]:
        await asyncio.sleep(0)
        return refs

    async def worker(scope: ly.Scope, refs: list[str]) -> None:
        async with review.session(scope, actor=scope.collection) as run:
            await run.publish(S1, "S1")
            for ref in refs:
                await search([ref])
                await asyncio.sleep(0)

    async def both() -> None:
        await asyncio.gather(worker(SCOPE, ["U1", "U2"]), worker(other, ["U3a"]))

    asyncio.run(both())
    assert review.ledger.state(SCOPE).retrieved == {"U1", "U2"}
    assert review.ledger.state(other).retrieved == {"U3a"}


def test_assessment_without_full_delivery_is_refused_and_kept(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_delivery(["U1"], ["U2"])
        with pytest.raises(Rejected) as rejected:
            run.record_assessment("K2", ["U2", "U3a"])
    assert rejected.value.code is ErrorCode.INVALID_EVIDENCE
    assert review.ledger.state(SCOPE).current == {}


def test_unsupported_store_explains_itself() -> None:
    with pytest.raises(ValueError, match="sqlite:///"):
        ly.configure("postgresql://localhost/review")


def test_file_store_records_provenance(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    handle = ly.configure(f"sqlite:///{db}", ids=counter_ids())
    with handle.session(SCOPE, actor="reviewer-1", run_id="run-7") as run:
        run.publish(S1, "S1")
    handle.close()
    with sqlite3.connect(db) as raw:
        row = raw.execute("SELECT actor, run_id, producer FROM events").fetchone()
    assert row == ("reviewer-1", "run-7", "lacunary.sdk")


def test_first_schema_upgrades_in_place(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as raw:
        raw.executescript(f"{_MIGRATIONS[0]}; PRAGMA user_version = 1;")
    db.chmod(0o600)
    SqliteStore(db).close()
    with sqlite3.connect(db) as raw:
        (version,) = raw.execute("PRAGMA user_version").fetchone()
        columns = {r[1] for r in raw.execute("PRAGMA table_info(events)")}
    assert version == len(_MIGRATIONS)
    assert {"actor", "run_id", "producer"} <= columns
