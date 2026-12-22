"""Integrity profiles, event family versions, error categories and the version manifest
(RPL-02, RPL-03, EVT-04, RUS-02, BLD-03, test T15)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import rfc8785

import lacunary as ly
from lacunary.application import Ledger
from lacunary.domain import CATEGORIES, ErrorCode, Rejected, Scope
from lacunary.domain.codec import encode_fact
from lacunary.stores import FAMILY_VERSIONS, SqliteStore, UnsupportedEvent, record_digest
from lacunary.stores import records as records_module
from tests.support import EVENTS, decode

SCOPE = Scope("demo", "synthetic", "portfolio")


def _load(ledger: Ledger, events: list[Any] = EVENTS) -> None:
    for event in events:
        ledger.submit(SCOPE, event["event_id"], [replace(decode(event), seq=0)])


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "review.db"


def test_new_streams_store_rfc8785_bodies(db: Path) -> None:
    store = SqliteStore(db)
    ledger = Ledger(store)
    fact = replace(decode(EVENTS[0]), seq=0)
    ledger.submit(SCOPE, "c1", [fact])
    [record] = store.events(SCOPE)
    expected = rfc8785.dumps({**encode_fact(record.fact), "family_version": "1.0"}).decode()
    assert record.body == expected
    assert store.head(SCOPE).profile == "lacunary-jcs/1"
    assert ledger.verify(SCOPE).level == "local"
    store.close()


def test_non_ascii_identity_round_trips_and_verifies() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="réviewer 🦉", role="reviewer") as run:
        run.publish(ly.decode_manifest(EVENTS[0]["payload"]), "S1")
        run.record_delivery(["U1"])
        run.record_assessment("K1", ["U1"])
    state = review.ledger.state(SCOPE)
    assert state.assessments[state.current["K1"]].actor == "réviewer 🦉"
    assert review.ledger.verify(SCOPE).level == "local"
    review.close()


def test_streams_keep_the_profile_they_were_written_with(db: Path) -> None:
    SqliteStore(db).close()
    with sqlite3.connect(db) as raw:
        raw.execute(
            "INSERT INTO streams (tenant, matter, collection, head, head_digest, integrity)"
            " VALUES ('demo', 'synthetic', 'portfolio', 0, 'genesis/1', 'lacunary-local/1')"
        )
    store = SqliteStore(db)
    ledger = Ledger(store)
    _load(ledger)
    record = store.events(SCOPE)[0]
    assert record.body == json.dumps(
        {**encode_fact(record.fact), "family_version": "1.0"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    assert ledger.verify(SCOPE).level == "local"
    store.close()


@pytest.fixture
def future_record(db: Path) -> Iterator[Path]:
    store = SqliteStore(db)
    ledger = Ledger(store)
    _load(ledger, EVENTS[:3])
    head = store.head(SCOPE)
    body = json.loads(store.events(SCOPE)[1].body)
    body.update(seq=4, event_id="E-future", family_version="2.0")
    text = rfc8785.dumps(body).decode()
    digest = record_digest(SCOPE, 4, head.digest, text, head.profile)
    store.close()
    with sqlite3.connect(db) as raw:
        raw.execute(
            "INSERT INTO events (tenant, matter, collection, seq, event_id, event_type, body,"
            " digest, prev_digest, command_key, recorded_at) VALUES"
            " ('demo', 'synthetic', 'portfolio', 4, 'E-future', 'retrieval.recorded', ?, ?, ?,"
            " 'future', '2027-01-01')",
            (text, digest, head.digest),
        )
        raw.execute("UPDATE streams SET head = 4, head_digest = ?", (digest,))
    yield db


def test_t15_replay_stops_at_a_future_event_family(future_record: Path) -> None:
    store = SqliteStore(future_record)
    ledger = Ledger(store)
    with pytest.raises(UnsupportedEvent) as stopped:
        ledger.state(SCOPE)
    assert (stopped.value.code, stopped.value.position) == (ErrorCode.UNSUPPORTED_EVENT, 3)
    result = ledger.verify(SCOPE)
    assert result.level == "failed" and result.position == 3
    assert "replayed through 3" in result.problems[0]
    assert ledger.state(SCOPE, as_of=3).head == 3  # history before it is still readable
    store.close()


def test_known_older_versions_are_translated(future_record: Path) -> None:
    def from_future(record: dict[str, Any]) -> dict[str, Any]:
        return {**record, "payload": {"refs": record["payload"]["refs"][:1]}}

    records_module.ADAPTERS[("retrieval.recorded", 2, 0)] = from_future
    try:
        store = SqliteStore(future_record)
        state = Ledger(store).state(SCOPE)
        assert state.head == 4 and state.activity["retrievals"] == 2
        store.close()
    finally:
        del records_module.ADAPTERS[("retrieval.recorded", 2, 0)]


def test_every_error_code_has_exactly_one_category() -> None:
    assert set(CATEGORIES) == set(ErrorCode)
    assert Rejected(ErrorCode.STALE_SNAPSHOT, None, "x").category == "state"


def test_versions_name_every_independent_part() -> None:
    found = ly.versions()
    assert set(found) == {
        "sdk",
        "event_families",
        "fact_contract",
        "interchange",
        "storage_schema",
        "integrity_profile",
        "checkpoint",
        "policy",
        "report",
        "metrics",
        "scoring",
    }
    assert set(found["event_families"]) == set(FAMILY_VERSIONS)
    assert found["integrity_profile"] == "lacunary-jcs/1"


def test_session_reports_carry_versions() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="a") as run:
        run.publish(ly.decode_manifest(EVENTS[0]["payload"]), "S1")
        from lacunary.stores.sqlite import STORAGE_SCHEMA

        assert run.report()["versions"]["storage_schema"] == STORAGE_SCHEMA
    review.close()
