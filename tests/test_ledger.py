"""The SQLite ledger: replay, restart, as-of reads, idempotency, failure atomicity and integrity."""

from __future__ import annotations

import copy
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lacunary.adapters.interchange import export_events, project
from lacunary.application import Ledger
from lacunary.domain import ErrorCode, Fact, Rejected, Scope
from lacunary.domain.codec import decode_fact, encode_fact
from lacunary.engine import explain, summarize
from lacunary.stores import Busy, SqliteStore, StreamWriter, UnsupportedSchema
from tests.support import EVENTS, EXPECTED, VALIDATOR, Event, carried, decode, oracle, run
from tests.test_properties import streams

SCOPE = Scope("demo", "synthetic", "portfolio")


def _unplaced(event: Event) -> Fact:
    return replace(decode(event), seq=0)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "review.db"


@pytest.fixture
def ledger(db: Path) -> Iterator[Ledger]:
    store = SqliteStore(db)
    yield Ledger(store)
    store.close()


def _load(ledger: Ledger, events: list[Event] = EVENTS) -> None:
    for event in events:
        ledger.submit(SCOPE, f"cmd-{event['event_id']}", [_unplaced(event)])


def test_fixture_through_the_ledger_matches_every_prefix(ledger: Ledger) -> None:
    derived = 0
    for end, event in enumerate(EVENTS, start=1):
        receipt = ledger.submit(SCOPE, f"cmd-{end}", [_unplaced(event)])
        derived += len(receipt.derived)
        assert (receipt.head, receipt.accepted) == (end + derived, (event["event_id"],))
        assert carried(ledger.state(SCOPE)) == EXPECTED[end - 1]
    assert derived == 1  # the amendment reopens K2
    assert ledger.verify(SCOPE).level == "local"


def test_restart_rebuilds_the_same_state(db: Path) -> None:
    first = SqliteStore(db)
    _load(Ledger(first))
    first.close()
    store = SqliteStore(db)
    reopened = Ledger(store)
    assert carried(reopened.state(SCOPE)) == EXPECTED[-1]
    head = len(EVENTS) + 1  # and one dependency.changed
    assert store.head(SCOPE).projection == {"seq": head, "snapshot": "S2"}
    assert reopened.verify(SCOPE).position == head
    store.close()


def test_t09_as_of_reads_history_after_the_amendment(ledger: Ledger) -> None:
    _load(ledger)
    sixth = ledger.state(SCOPE, as_of=6)
    current = explain(sixth, "K2").current
    assert current is not None and {c.unit for c in current.evidence} == {"U2", "U3a"}
    latest = explain(ledger.state(SCOPE), "K2").current
    assert latest is not None and {c.unit for c in latest.evidence} == {"U2", "U3b"}
    with pytest.raises(Rejected) as rejected:
        ledger.state(SCOPE, as_of=ledger.state(SCOPE).head + 1)
    assert rejected.value.code is ErrorCode.UNAVAILABLE_POSITION


@pytest.mark.parametrize("sizes", [[9], [1, 8], [3, 3, 3], [2, 5, 2], [4, 1, 1, 3]])
def test_batch_sizes_commit_the_same_state(ledger: Ledger, sizes: list[int]) -> None:
    start = 0
    for i, size in enumerate(sizes):
        batch = [_unplaced(e) for e in EVENTS[start : start + size]]
        ledger.submit(SCOPE, f"batch-{i}", batch)
        start += size
    assert carried(ledger.state(SCOPE)) == EXPECTED[-1]
    assert ledger.verify(SCOPE).level == "local"


def test_identical_retry_returns_the_original_receipt(ledger: Ledger) -> None:
    _load(ledger, EVENTS[:3])
    first = ledger.submit(SCOPE, "cmd-4", [_unplaced(EVENTS[3])])
    again = ledger.submit(SCOPE, "cmd-4", [_unplaced(EVENTS[3])])
    assert again.replayed and not first.replayed
    assert replace(again, replayed=False) == first
    assert ledger.state(SCOPE).head == 4


def test_reused_key_with_different_content_conflicts(ledger: Ledger, db: Path) -> None:
    _load(ledger, EVENTS[:3])
    with pytest.raises(Rejected) as rejected:
        ledger.submit(SCOPE, "cmd-E3", [_unplaced(EVENTS[3])])
    assert rejected.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    assert ledger.state(SCOPE).head == 3


def test_same_event_under_a_new_key_is_deduplicated(ledger: Ledger) -> None:
    _load(ledger, EVENTS[:3])
    receipt = ledger.submit(SCOPE, "other-key", [_unplaced(EVENTS[2])])
    assert (receipt.accepted, receipt.deduplicated, receipt.head) == ((), ("E3",), 3)


def test_rejected_command_writes_nothing_and_keeps_a_reason(ledger: Ledger, db: Path) -> None:
    _load(ledger, EVENTS[:3])
    bad = copy.deepcopy(EVENTS[3])
    bad["payload"]["question"] = "K3"
    with pytest.raises(Rejected):
        ledger.submit(SCOPE, "bad", [_unplaced(EVENTS[3]), _unplaced(bad)])
    store = SqliteStore(db)
    assert store.head(SCOPE).head == 3
    assert len(store.events(SCOPE)) == 3
    [reason] = store.rejections(SCOPE)
    assert (reason["command_key"], reason["code"]) == ("bad", "EVENT_ID_CONFLICT")
    store.close()


def test_t18_crash_before_commit_leaves_no_partial_write(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(ledger, EVENTS[:3])

    def crash(self: StreamWriter, projection: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(StreamWriter, "save_projection", crash)
        with pytest.raises(OSError):
            ledger.submit(SCOPE, "cmd-4", [_unplaced(e) for e in EVENTS[3:5]])
    assert ledger.state(SCOPE).head == 3
    assert ledger.verify(SCOPE).level == "local"
    receipt = ledger.submit(SCOPE, "cmd-4", [_unplaced(e) for e in EVENTS[3:5]])
    assert (receipt.head, receipt.replayed) == (5, False)


def test_t18_lost_acknowledgment_is_recovered_by_retry(db: Path) -> None:
    store = SqliteStore(db)
    _load(Ledger(store), EVENTS[:4])
    store.close()
    store = SqliteStore(db)  # the client restarts without the receipt for cmd-E4
    receipt = Ledger(store).submit(SCOPE, "cmd-E4", [_unplaced(EVENTS[3])])
    assert (receipt.replayed, receipt.head, receipt.accepted) == (True, 4, ("E4",))
    store.close()


def test_second_writer_on_the_same_file_catches_up(db: Path) -> None:
    store_a, store_b = SqliteStore(db), SqliteStore(db)
    a, b = Ledger(store_a), Ledger(store_b)
    _load(a, EVENTS[:2])
    assert b.state(SCOPE).head == 2
    a.submit(SCOPE, "a-3", [_unplaced(EVENTS[2])])
    receipt = b.submit(SCOPE, "b-4", [_unplaced(EVENTS[3])])
    assert receipt.head == 4
    assert carried(a.state(SCOPE)) == carried(b.state(SCOPE)) == EXPECTED[3]
    store_a.close()
    store_b.close()


def test_busy_writer_is_reported_not_waited_on_forever(db: Path) -> None:
    holder, waiter = SqliteStore(db), SqliteStore(db, busy_timeout_ms=50)
    with holder.write(SCOPE), pytest.raises(Busy):
        Ledger(waiter).submit(SCOPE, "cmd", [_unplaced(EVENTS[0])])
    holder.close()
    waiter.close()


def test_scopes_with_identical_ids_stay_apart(ledger: Ledger) -> None:
    other = Scope("demo", "synthetic", "elsewhere")
    _load(ledger)
    for event in EVENTS[:3]:
        ledger.submit(other, f"cmd-{event['event_id']}", [replace(_unplaced(event), scope=other)])
    assert carried(ledger.state(SCOPE)) == EXPECTED[-1]
    assert carried(ledger.state(other)) == EXPECTED[2]
    with pytest.raises(Rejected) as rejected:
        ledger.submit(SCOPE, "wrong", [replace(_unplaced(EVENTS[0]), scope=other)])
    assert rejected.value.code is ErrorCode.WRONG_SCOPE


def test_export_replays_in_the_reference_checker(ledger: Ledger) -> None:
    _load(ledger)
    exported = export_events(ledger.facts(SCOPE))
    assert all(VALIDATOR.is_valid(e) for e in exported)
    assert exported == EVENTS
    assert oracle().replay(exported) == EXPECTED


def test_codec_round_trips_every_fixture_event() -> None:
    for event in EVENTS:
        fact = decode_fact(event)
        assert decode_fact(encode_fact(fact)) == fact


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        ("UPDATE events SET body = replace(body, '\"U1\"', '\"U9\"') WHERE seq = 2", "digest"),
        ("DELETE FROM events WHERE seq = 5", "sequence gap"),
        ("UPDATE events SET prev_digest = 'x' WHERE seq = 3", "chain broken"),
        ("UPDATE streams SET projection = '{}'", "projection differs"),
    ],
)
def test_verify_detects_tampering(db: Path, sql: str, problem: str) -> None:
    store = SqliteStore(db)
    _load(Ledger(store))
    store.close()
    with sqlite3.connect(db) as raw:
        # An operator with complete write control can remove the guards; verification still sees it.
        raw.executescript(
            "DROP TRIGGER events_are_append_only_update;"
            " DROP TRIGGER events_are_append_only_delete;"
        )
        raw.execute(sql)
    store = SqliteStore(db)
    result = Ledger(store).verify(SCOPE)
    assert result.level == "failed"
    assert problem in result.problems[0]
    store.close()


@pytest.mark.parametrize(
    "sql", ["UPDATE events SET body = '{}' WHERE seq = 2", "DELETE FROM events WHERE seq = 9"]
)
def test_accepted_events_cannot_be_edited_or_removed(db: Path, sql: str) -> None:
    store = SqliteStore(db)
    _load(Ledger(store))
    store.close()
    with (
        sqlite3.connect(db) as raw,
        pytest.raises(sqlite3.IntegrityError, match=r"immutable|removed"),
    ):
        raw.execute(sql)


def test_newer_schema_is_refused(db: Path) -> None:
    SqliteStore(db).close()
    with sqlite3.connect(db) as raw:
        raw.execute("PRAGMA user_version = 99")
    with pytest.raises(UnsupportedSchema):
        SqliteStore(db)


def test_new_database_is_private_to_its_owner(db: Path) -> None:
    SqliteStore(db).close()
    assert db.stat().st_mode & 0o077 == 0


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams(), st.lists(st.integers(1, 5), max_size=8))
def test_ledger_agrees_with_the_pure_engine(events: list[Event], sizes: list[int]) -> None:
    store = SqliteStore(":memory:")
    ledger = Ledger(store)
    scope = Scope("t", "m", "c")
    try:
        expected: Any = project(run(events))
    except Rejected as exc:
        expected = exc.code
    start = 0
    outcome: Any
    try:
        for i, size in enumerate([*sizes, len(events)]):
            # Let the ledger place facts: derived facts take positions of their own.
            batch = [replace(decode(e), seq=0) for e in events[start : start + size]]
            if batch:
                ledger.submit(scope, f"c{i}", batch)
            start += size
        outcome = carried(ledger.state(scope))
    except Rejected as exc:
        outcome = exc.code
    assert outcome == expected
    if not isinstance(expected, ErrorCode):
        assert ledger.verify(scope).level == "local"
        found, pure = summarize(ledger.state(scope)), summarize(run(events))
        assert replace(found, seq=0, transition=None) == replace(pure, seq=0, transition=None)
    store.close()
