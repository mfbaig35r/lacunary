"""Shared test harness: fixture loading, schema validation and replay through the engine."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from jsonschema import Draft202012Validator

from lacunary.adapters.interchange import decode_event, loads, project
from lacunary.domain import DERIVED, ErrorCode, Fact, Rejected
from lacunary.engine import ReviewState, apply_batch

ROOT = Path(__file__).resolve().parents[1]

Event = dict[str, Any]


def read(relative: str) -> Any:
    return loads((ROOT / relative).read_text(encoding="utf-8"))


VALIDATOR = Draft202012Validator(read("contracts/projection.schema.json"))
EVENTS: list[Event] = read("fixtures/amendment.json")
EXPECTED: list[dict[str, Any]] = read("fixtures/expected.json")
INVALID: list[dict[str, Any]] = read("fixtures/invalid.json")


def decode(event: Event) -> Fact:
    if not VALIDATOR.is_valid(event):
        raise Rejected(ErrorCode.SCHEMA, event.get("event_id"), "fails the projection contract")
    return decode_event(event)


def replay(events: Iterable[Event]) -> list[dict[str, Any]]:
    """One event per batch, projecting after each accepted event, like the reference checker."""
    state = ReviewState()
    projections = []
    for event in events:
        applied = apply_batch(state, [decode(event)])
        state = applied.state
        if applied.accepted:
            projections.append(project(state))
    return projections


def run(events: Sequence[Event], batch_sizes: Iterable[int] = ()) -> ReviewState:
    """Apply events in consecutive batches of the given sizes; the remainder forms one batch."""
    state, start = ReviewState(), 0
    for size in [*batch_sizes, len(events)]:
        batch = events[start : start + size]
        if batch:
            state = apply_batch(state, [decode(e) for e in batch]).state
        start += size
    return state


def state_at(seq: int) -> ReviewState:
    return run(EVENTS[:seq])


def oracle() -> ModuleType:
    """The handoff's reference checker, loaded unmodified."""
    spec = importlib.util.spec_from_file_location("lacunary_oracle", ROOT / "checks" / "verify.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REGRESSIONS = ROOT / "tests" / "regressions"
INPUT_VERSION = "projection/1"


def save_counterexample(case: str, events: list[Event], expected: Any, found: Any) -> str:
    """Keep a failing input so it can become a permanent regression (TST-01). Hypothesis replays
    its minimized example last, so the file left behind is the minimal one. Returns the JSON,
    which also lands in the failure message for runs in throwaway worktrees."""
    record = {
        "case": case,
        "input_version": INPUT_VERSION,
        "events": events,
        "expected": expected,
        "found": found,
    }
    text = json.dumps(record, indent=2, sort_keys=True, default=str)
    pending = REGRESSIONS / "pending"
    pending.mkdir(parents=True, exist_ok=True)
    (pending / f"{case}.json").write_text(text + "\n", encoding="utf-8")
    return text


def carried(state: ReviewState) -> dict[str, Any]:
    """The projection of a ledger that carried fixture events, positioned as the fixture states
    it: the ledger adds derived facts (answers superseded or reopened) at positions of their own,
    and the fixture does not. Their exact count is subtracted, so a missing or extra derived fact
    still shows."""
    derived = sum(isinstance(f, DERIVED) for f in state.seen.values())
    found = project(state)
    return {**found, "seq": found["seq"] - derived}
