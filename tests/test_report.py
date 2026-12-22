"""The local report and the unbound activity mode in the engine."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from lacunary.application import Ledger, build_report, render_markdown
from lacunary.domain import UNBOUND, ErrorCode, Fact, Rejected, Scope
from lacunary.domain.codec import decode_fact
from lacunary.engine import ReviewState, apply_batch, summarize
from lacunary.stores import SqliteStore
from tests.support import EVENTS, decode

SCOPE = Scope("demo", "synthetic", "portfolio")


@pytest.fixture
def ledger() -> Iterator[Ledger]:
    store = SqliteStore(":memory:")
    ledger = Ledger(store)
    for event in EVENTS:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])
    yield ledger
    store.close()


def _report(ledger: Ledger, seq: int) -> dict[str, Any]:
    """The report after the command that carried fixture event `seq`, derived facts included."""
    facts = ledger.facts(SCOPE)
    positions = {f.event_id: f.seq for f in facts}
    after = facts[-1].seq if seq == len(EVENTS) else positions[EVENTS[seq]["event_id"]] - 1
    return build_report(ledger.state(SCOPE, as_of=after), ledger.verify(SCOPE))


def test_final_report_numbers_and_blocker(ledger: Ledger) -> None:
    report = _report(ledger, 9)
    coverage = report["coverage"]
    assert coverage["delivered"]["count"] == {
        "pair": [3, 3],
        "percent": "100.0",
        "unavailable": None,
    }
    assert coverage["questions"]["count"]["percent"] == "66.7"
    assert coverage["questions"]["weight"]["pair"] == [8, 10]
    assert sum(report["statuses"].values()) == 3
    assert report["statuses"]["blocked"] == 1
    assert report["next_action"] is None and report["stop_reason"] == "ONLY_BLOCKED_WORK"
    assert "D3 is unparsed" in report["blocked"][0]["reason"]
    assert report["integrity"]["level"] == "local"
    assert [h["cites"] for h in report["history"]["K2"]] == [["U2", "U3a"], ["U2", "U3b"]]


def test_report_after_the_amendment_explains_the_reopening(ledger: Ledger) -> None:
    report = _report(ledger, 7)
    assert report["next_action"]["question"] == "K2"
    assert report["next_action"]["missing_units"] == ["U3b"]
    [stale] = report["stale"]
    assert "U3a replaced by U3b" in stale["reason"]
    assert report["current"] == [
        {
            "question": "K1",
            "assessment": "A1",
            "cites": ["U1"],
            "actor": None,  # fixture facts carry no session context
            "role": None,
            "adverse": False,
        }
    ]


def test_markdown_carries_numbers_blockers_and_notice(ledger: Ledger) -> None:
    text = render_markdown(_report(ledger, 7))
    assert "| Delivered | 2/3 (66.7%) | 5/10 (50.0%) |" in text
    assert "**K2**" in text and "U3a replaced by U3b" in text
    assert "D3 is unparsed" in text
    assert "does not give legal opinions" in text


def test_unbound_report_withholds_percentages() -> None:
    store = SqliteStore(":memory:")
    ledger = Ledger(store)
    fact = replace(decode(EVENTS[1]), seq=0, snapshot=UNBOUND)
    ledger.submit(SCOPE, "c1", [fact])
    report = build_report(ledger.state(SCOPE), ledger.verify(SCOPE))
    assert report["snapshot"] is None
    assert all(
        row[k]["percent"] is None
        for row in report["coverage"].values()
        for k in ("count", "weight")
    )
    assert report["limitations"][0].startswith("No inventory has been published")
    assert "3 references were observed before any inventory" in " ".join(report["limitations"])
    store.close()


def _unbound(event: dict[str, Any], seq: int) -> Fact:
    """The marker is outside the fixture contract's ID pattern, so skip schema validation."""
    raw = copy.deepcopy(event)
    raw["seq"], raw["snapshot"] = seq, UNBOUND
    return decode_fact(raw)


def test_unbound_activity_never_enters_coverage() -> None:
    state = apply_batch(
        ReviewState(),
        [_unbound(EVENTS[1], 1), _unbound(EVENTS[2], 2), replace(decode(EVENTS[0]), seq=3)],
    ).state
    summary = summarize(state)
    assert summary.retrieved.count.as_pair() == [0, 3]
    assert summary.delivered.count.as_pair() == [0, 3]
    assert summary.unbound_refs == 3
    assert summary.activity == {"retrievals": 1, "deliveries": 1, "manifests": 1}


def test_unbound_delivery_cannot_be_cited() -> None:
    state = apply_batch(
        ReviewState(), [replace(decode(EVENTS[0]), seq=1), _unbound(EVENTS[2], 2)]
    ).state
    answer = copy.deepcopy(EVENTS[3])
    answer["seq"], answer["payload"]["evidence"][0]["delivery"] = 3, "E3"
    with pytest.raises(Rejected) as rejected:
        apply_batch(state, [decode(answer)])
    assert rejected.value.code is ErrorCode.INVALID_EVIDENCE


def test_unbound_assessment_and_reserved_snapshot_are_refused() -> None:
    with pytest.raises(Rejected) as unbound:
        apply_batch(ReviewState(), [_unbound(EVENTS[3], 1)])
    assert unbound.value.code is ErrorCode.STALE_SNAPSHOT
    with pytest.raises(Rejected) as reserved:
        apply_batch(ReviewState(), [_unbound(EVENTS[0], 1)])
    assert reserved.value.code is ErrorCode.RESERVED_SNAPSHOT
