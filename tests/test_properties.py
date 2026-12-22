"""Generated streams: the engine agrees with the reference checker at every prefix, and batching
never changes the result (X08 for the pure engine)."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from lacunary.adapters.interchange import project
from lacunary.domain import Rejected
from tests.support import VALIDATOR, Event, oracle, replay, run, save_counterexample

ORACLE = oracle()
SCOPE = {"tenant": "t", "matter": "m", "collection": "c"}
DOCS = ("D1", "D2", "D3")
KEYS = ("K1", "K2", "K3", "K4")


def _envelope(seq: int, snapshot: str, kind: str, payload: dict[str, Any]) -> Event:
    return {
        "schema_version": "projection/1",
        "scope": SCOPE,
        "seq": seq,
        "snapshot": snapshot,
        "event_id": f"E{seq}",
        "event_type": kind,
        "payload": payload,
    }


def _subset(
    draw: st.DrawFn, items: list[str], max_size: int | None = None, min_size: int = 0
) -> list[str]:
    if not items:
        return []
    return sorted(draw(st.sets(st.sampled_from(items), min_size=min_size, max_size=max_size)))


@st.composite
def streams(draw: st.DrawFn) -> list[Event]:
    """Review-shaped streams over a tiny universe: manifests that amend one document and carry
    questions forward, deliveries aimed at what questions need, and mostly valid assessments."""
    regions = {d: draw(st.integers(0, 2)) for d in DOCS}
    events: list[Event] = []
    seq, snapshot = 0, 0
    revs: dict[str, str] = {}
    states: dict[str, str] = {}
    units: list[str] = []
    questions: list[dict[str, Any]] = []
    full_by_delivery: dict[str, list[str]] = {}

    def alias(doc: str, region: int) -> str:
        return f"U{doc}{revs[doc]}{region}"

    def answerable() -> list[dict[str, Any]]:
        delivered = {u for full in full_by_delivery.values() for u in full}
        return [
            q
            for q in questions
            if q["requires"] and not q["blocked_by"] and set(q["requires"]) <= delivered
        ]

    for _ in range(draw(st.integers(1, 24))):
        if events and draw(st.integers(0, 9)) == 0:
            events.append(draw(st.sampled_from(events)))  # exact retry
            continue
        kinds = ["manifest", "retrieve", "deliver", "deliver", "assess", "assess"]
        kind = draw(st.sampled_from(kinds)) if revs else "manifest"
        seq += 1
        if kind == "manifest":
            snapshot += 1
            amend = bool(revs) and draw(st.integers(0, 2)) > 0
            renamed: dict[str, str] = {}
            if amend:
                doc = draw(st.sampled_from(DOCS))
                before = [alias(doc, r) for r in range(regions[doc])]
                revs[doc] = "b" if revs[doc] == "a" else "a"
                renamed = {old: alias(doc, r) for r, old in enumerate(before)}
            else:
                revs = {d: draw(st.sampled_from("ab")) for d in DOCS}
                states = {d: draw(st.sampled_from(["parsed"] * 3 + ["unparsed"])) for d in DOCS}
            unit_rows: list[dict[str, Any]] = [
                {"ref": alias(d, r), "doc": d, "rev": revs[d], "weight": draw(st.integers(0, 5))}
                for d in DOCS
                if states[d] == "parsed"
                for r in range(regions[d])
            ]
            units = [u["ref"] for u in unit_rows]
            if amend:
                for q in questions:
                    q["requires"] = sorted(renamed.get(u) or u for u in q["requires"])
                    if draw(st.integers(0, 3)) == 0:
                        q["weight"] = draw(st.integers(0, 6))
            else:
                questions = [
                    {
                        "id": key,
                        "subject": "F1",
                        "objective": draw(st.sampled_from(["obj-1", "obj-2"])),
                        "requires": _subset(
                            draw, units, 2, min_size=0 if draw(st.integers(0, 3)) == 0 else 1
                        ),
                        "blocked_by": [d for d in DOCS if states[d] != "parsed"][:1]
                        if draw(st.integers(0, 3)) == 0
                        else [],
                        "weight": draw(st.integers(0, 6)),
                    }
                    for key in KEYS
                    if draw(st.booleans())
                ]
            payload: dict[str, Any] = {
                "documents": [{"id": d, "rev": revs[d], "state": states[d]} for d in DOCS],
                "units": unit_rows,
                "questions": [dict(q) for q in questions],
            }
            events.append(_envelope(seq, f"S{snapshot}", "manifest.published", payload))
        elif kind == "retrieve":
            refs = _subset(draw, units)
            events.append(_envelope(seq, f"S{snapshot}", "retrieval.recorded", {"refs": refs}))
        elif kind == "deliver":
            if draw(st.booleans()) and questions:
                full = sorted(draw(st.sampled_from(questions))["requires"])
            else:
                full = _subset(draw, units)
            partial = _subset(draw, [u for u in units if u not in full])
            full_by_delivery[f"E{seq}"] = full
            payload = {"boundary": "model", "ack": True, "full": full, "partial": partial}
            events.append(_envelope(seq, f"S{snapshot}", "delivery.recorded", payload))
        else:
            pool = answerable() if draw(st.integers(0, 5)) > 0 else questions  # some invalid
            if not pool:
                seq -= 1
                continue
            question = draw(st.sampled_from(pool))
            evidence = []
            for unit in question["requires"]:
                sources = [e for e, full in full_by_delivery.items() if unit in full]
                delivery = draw(st.sampled_from(sources)) if sources else "E1"
                evidence.append({"unit": unit, "delivery": delivery})
            if not evidence:
                evidence = [{"unit": draw(st.sampled_from(units or ["U0"])), "delivery": "E1"}]
            payload = {
                "assessment_id": f"A{seq}",
                "question": question["id"],
                "disposition": "present",
                "evidence": evidence,
            }
            events.append(_envelope(seq, f"S{snapshot}", "assessment.recorded", payload))
    return events


def _outcome(replayer: Any, events: list[Event]) -> tuple[str, Any]:
    try:
        return "ok", replayer(events)
    except Rejected as exc:
        return "rejected", str(exc.code)
    except ORACLE.Invalid as exc:
        return "rejected", str(exc)


SETTINGS = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@SETTINGS
@given(streams())
def test_engine_matches_reference_checker(events: list[Event]) -> None:
    assert all(VALIDATOR.is_valid(e) for e in events)
    found, expected = _outcome(replay, events), _outcome(ORACLE.replay, events)
    if found != expected:
        saved = save_counterexample("engine-vs-reference", events, expected, found)
        pytest.fail(f"engine disagrees with the reference checker; saved:\n{saved}")


@SETTINGS
@given(streams(), st.lists(st.integers(1, 5), max_size=8))
def test_batching_never_changes_the_result(events: list[Event], sizes: list[int]) -> None:
    whole = _outcome(lambda e: project(run(e)), events)
    batched = _outcome(lambda e: project(run(e, sizes)), events)
    assert whole == batched
