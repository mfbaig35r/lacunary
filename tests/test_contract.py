"""The fact/1 contract: everything the engine and SDK produce validates, and malformed records do
not (EVT-02)."""

from __future__ import annotations

import copy
import sys
from collections.abc import Iterable
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings

import lacunary as ly
from lacunary.adapters import contract
from lacunary.adapters.contract import decode_record, validate_record
from lacunary.domain import ErrorCode, Fact, Rejected
from lacunary.domain.codec import encode_fact
from lacunary.engine import ReviewState
from tests import test_catalog, test_dependencies, test_inventory
from tests.support import EVENTS, Event, decode, run
from tests.test_properties import streams


def _facts(state: ReviewState) -> Iterable[Fact]:
    return state.seen.values()


def _sdk_facts(mode: str) -> list[Fact]:
    review = ly.configure("sqlite:///:memory:", mode=mode)
    with review.session(ly.Scope("t", "m", "c"), actor="reviewer 1", role="reviewer") as run_:
        run_.publish(test_catalog.portfolio(), "S1")
        test_catalog.Pipeline(review).run()
        run_.record(run_.capture_degraded("store briefly read-only", ["call c-1"]))
        marker = run_.open_degradations()[0].event_id
        run_.reconcile_capture(marker, "lost", "host access log")
    facts = review.ledger.facts(ly.Scope("t", "m", "c"))
    review.close()
    return facts


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param(lambda: _facts(run(EVENTS)), id="worked case"),
        pytest.param(lambda: _facts(test_dependencies.answered().state), id="dependencies"),
        pytest.param(
            lambda: _facts(test_inventory._state(test_inventory._publish(test_inventory.T05))),
            id="inventory",
        ),
        pytest.param(lambda: _sdk_facts("observe"), id="sdk observe"),
        pytest.param(lambda: _sdk_facts("controlled"), id="sdk controlled"),
    ],
)
def test_every_produced_fact_validates(facts: Any) -> None:
    for fact in facts():
        record = encode_fact(fact)
        validate_record(record)
        assert decode_record(record) == fact


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams())
def test_generated_streams_validate(events: list[Event]) -> None:
    for event in events:
        validate_record(encode_fact(decode(event)))


def test_records_written_before_optional_fields_were_dropped_still_validate() -> None:
    old = {
        "scope": {"tenant": "t", "matter": "m", "collection": "c"},
        "seq": 3,
        "snapshot": "S1",
        "event_id": "E3",
        "event_type": "call.started",
        "payload": {"call_id": "c1", "operation": "retrieve", "target": "search", "parent": None},
    }
    validate_record(old)


BASE = encode_fact(decode(EVENTS[5]))


@pytest.mark.parametrize(
    ("change", "where"),
    [
        (lambda r: r["payload"].update(note="secret clause text"), "payload: violates additional"),
        (lambda r: r.update(event_type="assessment.deleted"), "event_type"),
        (lambda r: r.update(event_id="E 6"), "event_id"),
        (lambda r: r.update(seq=6.0), "seq"),
        (lambda r: r.update(seq=0), "seq"),
        (lambda r: r["payload"].update(evidence=[]), "payload/evidence"),
        (lambda r: r["payload"].pop("question"), "payload"),
        (lambda r: r["payload"].update(adverse="yes"), "payload/adverse"),
        (lambda r: r["scope"].update(tenant=["t"]), "scope/tenant"),
    ],
)
def test_malformed_records_are_refused_with_a_path(change: Any, where: str) -> None:
    record = copy.deepcopy(BASE)
    change(record)
    with pytest.raises(Rejected) as rejected:
        validate_record(record)
    assert rejected.value.code is ErrorCode.SCHEMA
    assert rejected.value.detail.startswith(where)


def test_negative_weight_in_a_manifest_is_refused() -> None:
    record = encode_fact(decode(EVENTS[0]))
    record["payload"]["units"][0]["weight"] = -1
    with pytest.raises(Rejected):
        validate_record(record)


def test_missing_jsonschema_gives_install_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    contract._validators.cache_clear()
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    with pytest.raises(ImportError, match=r'pip install "lacunary\[contracts\]"'):
        validate_record(BASE)
    monkeypatch.undo()
    contract._validators.cache_clear()
    validate_record(BASE)


def test_schema_ships_inside_the_package() -> None:
    assert contract.schema()["$id"] == contract.SCHEMA_ID


def test_rejection_reasons_never_repeat_record_content() -> None:
    record = copy.deepcopy(BASE)
    record["payload"]["conclusion"] = ["Clause 14 caps liability at fees paid"]
    with pytest.raises(Rejected) as rejected:
        validate_record(record)
    assert "Clause 14" not in str(rejected.value)
    assert rejected.value.detail == "payload/conclusion: violates type"


def test_stored_bodies_validate_with_their_family_version() -> None:
    import json as _json

    from lacunary.stores import CURRENT_PROFILE
    from lacunary.stores.records import encode_record

    for event in EVENTS:
        validate_record(_json.loads(encode_record(decode(event), CURRENT_PROFILE)))


def test_schema_file_is_generated_from_the_build_script() -> None:
    import importlib.util

    from tests.support import ROOT

    spec = importlib.util.spec_from_file_location(
        "build", ROOT / "scripts" / "build_fact_schema.py"
    )
    assert spec is not None and spec.loader is not None
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    shipped = (ROOT / "src" / "lacunary" / "contracts" / "fact.schema.json").read_text()
    assert shipped == build.render(), "run: uv run python scripts/build_fact_schema.py"
