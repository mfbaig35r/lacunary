"""Ports and their conformance checks, and the same input through two event stores (EXT-03, T03)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings

from lacunary import conformance
from lacunary.adapters.interchange import project
from lacunary.application import Ledger, OwnerAuthorizer, StaticPolicy
from lacunary.application.ledger import utc_now
from lacunary.domain import Rejected, Scope
from lacunary.engine import WeightedRanker, rank
from lacunary.stores import (
    DirectoryBlobStore,
    EventStore,
    MemoryBlobStore,
    MemoryStore,
    SqliteStore,
)
from tests.support import EVENTS, EXPECTED, Event, carried, decode
from tests.test_properties import streams

SCOPE = Scope("demo", "synthetic", "portfolio")


@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(lambda tmp: lambda: SqliteStore(tmp / "c.db"), id="sqlite file"),
        pytest.param(lambda tmp: lambda: SqliteStore(":memory:"), id="sqlite memory"),
        pytest.param(lambda tmp: MemoryStore, id="memory"),
    ],
)
def test_event_stores_conform(tmp_path: Path, factory: Any) -> None:
    conformance.check_event_store(factory(tmp_path))


@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(lambda tmp: lambda: DirectoryBlobStore(tmp / "blobs"), id="directory"),
        pytest.param(lambda tmp: MemoryBlobStore, id="memory"),
    ],
)
def test_blob_stores_conform(tmp_path: Path, factory: Any) -> None:
    conformance.check_blob_store(factory(tmp_path))


def test_shipped_ports_conform() -> None:
    conformance.check_authorizer(OwnerAuthorizer("owner"), "owner")
    conformance.check_ranker(WeightedRanker(risk=1.0, cost=0.2, novelty=0.3))
    conformance.check_clock(utc_now)
    conformance.check_policy_provider(StaticPolicy())
    conformance.check_assessment_validator(type("NoRules", (), {"validate": lambda *a: []})())
    conformance.check_telemetry_sink(
        type("Null", (), {"metric": lambda *a: None, "diagnostic": lambda *a: None})()
    )


def test_a_broken_store_fails_with_the_rule_named() -> None:
    class Forgetful(MemoryStore):
        def secret(self, name: str) -> bytes:
            import os

            return os.urandom(32)

    with pytest.raises(conformance.ConformanceError, match="secrets are stable"):
        conformance.check_event_store(Forgetful)


def test_a_permissive_authorizer_fails_conformance() -> None:
    class Open(OwnerAuthorizer):
        def allows(self, principal: str, action: Any, scope: Scope) -> bool:
            return True

    with pytest.raises(conformance.ConformanceError, match="denied by default"):
        conformance.check_authorizer(Open("owner"), "owner")


def _drive(store: EventStore, events: list[Event], sizes: list[int]) -> Any:
    ledger = Ledger(store)
    start = 0
    try:
        for i, size in enumerate([*sizes, len(events)]):
            batch = [decode(e) for e in events[start : start + size]]
            if batch:
                ledger.submit(batch[0].scope, f"c{i}", batch)
            start += size
    except Rejected as exc:
        return ("rejected", exc.code)
    scope = decode(events[0]).scope
    state = ledger.state(scope)
    return (
        project(state),
        {a: r.evidence for a, r in state.assessments.items()},
        [(g.id, g.blockers) for g in rank(state).blocked],
        [g.id for g in rank(state).actionable],
        ledger.verify(scope).level,
    )


def test_t03_the_worked_case_is_identical_in_both_stores(tmp_path: Path) -> None:
    sqlite = _drive(SqliteStore(tmp_path / "a.db"), EVENTS, [3, 3])
    memory = _drive(MemoryStore(), EVENTS, [3, 3])
    assert sqlite == memory


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams())
def test_t03_generated_streams_are_identical_in_both_stores(events: list[Event]) -> None:
    assert _drive(SqliteStore(":memory:"), events, [2, 3]) == _drive(MemoryStore(), events, [2, 3])


def test_memory_store_runs_the_full_ledger_lifecycle() -> None:
    store = MemoryStore()
    ledger = Ledger(store)
    for event in EVENTS:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])
    head = ledger.checkpoint(SCOPE)
    reopened = Ledger(store)
    assert reopened.restored_from == {} and carried(reopened.state(SCOPE)) == EXPECTED[-1]
    assert reopened.restored_from[SCOPE] == f"checkpoint at {head}"


Factory = Callable[[], EventStore]
