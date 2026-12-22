"""Engine policy, checkpoints and store ownership (RUS-01, SEC-01, test T19)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lacunary.adapters.interchange import project
from lacunary.application import Ledger
from lacunary.domain import ErrorCode, Rejected, Scope
from lacunary.engine import (
    DEFAULT_POLICY,
    IncompatibleCheckpoint,
    Policy,
    ReviewState,
    apply_batch,
    restore,
    snapshot,
)
from lacunary.stores import InsecureStore, OwnerMismatch, SqliteStore
from tests import test_dependencies, test_inventory
from tests.support import EVENTS, EXPECTED, Event, carried, decode, run
from tests.test_properties import streams

SCOPE = Scope("demo", "synthetic", "portfolio")


def _scenarios() -> list[Callable[[], ReviewState]]:
    return [
        *(lambda n=n: run(EVENTS[:n]) for n in range(len(EVENTS) + 1)),
        lambda: test_dependencies.answered().state,
        lambda: test_inventory._state(test_inventory._publish(test_inventory.T05)),
    ]


@pytest.mark.parametrize("build", _scenarios())
def test_restore_reproduces_the_logical_state(build: Callable[[], ReviewState]) -> None:
    state = build()
    restored = restore(snapshot(state))
    assert restored == state
    assert list(restored.deliveries) == list(state.deliveries)  # order decides "latest"


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams(), st.data())
def test_restore_then_continue_equals_never_stopping(events: list[Event], data: Any) -> None:
    cut = data.draw(st.integers(0, len(events)), label="cut")
    try:
        whole = project(run(events))
    except Rejected:
        return
    head = run(events[:cut])
    resumed = apply_batch(restore(snapshot(head)), [decode(e) for e in events[cut:]]).state
    assert project(resumed) == whole


@pytest.mark.parametrize(
    "damage",
    [
        lambda b: b.replace(b'"head":9', b'"head":8'),
        lambda b: b.replace(b'"U3b"', b'"U3c"'),
        lambda b: b.replace(b"lacunary-checkpoint/1", b"lacunary-checkpoint/9"),
        lambda b: b[:40],
    ],
)
def test_damaged_checkpoints_are_refused(damage: Callable[[bytes], bytes]) -> None:
    with pytest.raises(IncompatibleCheckpoint):
        restore(damage(snapshot(run(EVENTS))))


def test_checkpoint_is_bound_to_its_policy() -> None:
    body = snapshot(run(EVENTS))
    with pytest.raises(IncompatibleCheckpoint, match="policy/1"):
        restore(body, Policy(revision="policy/2"))


def test_batches_are_bounded_by_policy() -> None:
    with pytest.raises(Rejected) as rejected:
        apply_batch(ReviewState(), [decode(e) for e in EVENTS], Policy(max_batch=4))
    assert rejected.value.code is ErrorCode.BATCH_TOO_LARGE


def test_policy_names_the_counted_boundary() -> None:
    host = Policy(boundary="host")
    with pytest.raises(Rejected) as rejected:
        apply_batch(ReviewState(), [decode(e) for e in EVENTS[:3]], host)
    assert rejected.value.code is ErrorCode.UNSUPPORTED_BOUNDARY


def _load(db: Path, policy: Policy = DEFAULT_POLICY) -> tuple[SqliteStore, Ledger]:
    store = SqliteStore(db)
    ledger = Ledger(store, policy=policy)
    for event in EVENTS:
        ledger.submit(SCOPE, f"cmd-{event['event_id']}", [replace(decode(event), seq=0)])
    return store, ledger


def test_t19_cold_start_from_a_checkpoint_matches_full_replay(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    store, ledger = _load(db)
    head = ledger.checkpoint(SCOPE)
    assert head == len(EVENTS) + 1  # the amendment's dependency.changed
    store.close()
    store = SqliteStore(db)
    reopened = Ledger(store)
    assert carried(reopened.state(SCOPE)) == EXPECTED[-1]
    assert reopened.restored_from[SCOPE] == f"checkpoint at {head}"
    assert reopened.state(SCOPE) == reopened.state(SCOPE, as_of=head)
    store.close()


def test_checkpoint_plus_tail_and_small_batches(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    store = SqliteStore(db)
    ledger = Ledger(store, policy=Policy(max_batch=2))
    for event in EVENTS[:5]:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])
    ledger.checkpoint(SCOPE)
    for event in EVENTS[5:]:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])
    store.close()
    store = SqliteStore(db)
    reopened = Ledger(store, policy=Policy(max_batch=2))
    assert carried(reopened.state(SCOPE)) == EXPECTED[-1]
    assert reopened.restored_from[SCOPE] == "checkpoint at 5"
    store.close()


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("UPDATE checkpoints SET body = substr(body, 1, 50)", "unreadable"),
        ("UPDATE checkpoints SET head_digest = 'x'", "the ledger at its position has changed"),
    ],
)
def test_untrustworthy_checkpoint_falls_back_to_replay(
    tmp_path: Path, sql: str, reason: str
) -> None:
    db = tmp_path / "review.db"
    store, ledger = _load(db)
    ledger.checkpoint(SCOPE)
    store.close()
    with sqlite3.connect(db) as raw:
        raw.execute(sql)
    store = SqliteStore(db)
    reopened = Ledger(store)
    assert carried(reopened.state(SCOPE)) == EXPECTED[-1]
    assert reopened.restored_from[SCOPE].startswith(
        f"full replay; checkpoint at {len(EVENTS) + 1} refused"
    )
    assert reason in reopened.restored_from[SCOPE]
    store.close()


def test_a_stream_keeps_the_policy_it_was_written_with(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    store, _ = _load(db)
    other = Ledger(store, policy=Policy(revision="policy/2"))
    with pytest.raises(Rejected) as rejected:
        other.submit(SCOPE, "late", [replace(decode(EVENTS[0]), seq=0, event_id="E-new")])
    assert rejected.value.code is ErrorCode.POLICY_MISMATCH
    assert store.policy(SCOPE) == "policy/1"
    store.close()


def test_store_refuses_files_other_users_can_read(tmp_path: Path) -> None:
    db = tmp_path / "shared.db"
    SqliteStore(db).close()
    db.chmod(0o644)
    with pytest.raises(InsecureStore, match="chmod 600"):
        SqliteStore(db)
    SqliteStore(db, allow_shared=True).close()


def test_store_has_one_owner(tmp_path: Path) -> None:
    db = tmp_path / "review.db"
    store = SqliteStore(db, owner="fahad")
    assert store.owner == "fahad"
    store.close()
    with pytest.raises(OwnerMismatch, match="belongs to fahad"):
        SqliteStore(db, owner="someone-else")
    SqliteStore(db, owner="fahad").close()
