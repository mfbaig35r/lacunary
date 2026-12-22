"""The reduced projection interchange format (CAT-02) used by engine tests and fixtures.

It carries trusted, prevalidated synthetic facts and omits transport identity and integrity. Never
accept it at a public write endpoint. Validate each event against `contracts/projection.schema.json`
before decoding; `decode_event` assumes a schema-valid mapping.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from lacunary.application.projection import projection
from lacunary.domain import DERIVED, Fact
from lacunary.domain.codec import INTERCHANGE_VERSION, decode_fact, encode_fact
from lacunary.engine import ReviewState

SCHEMA_VERSION = INTERCHANGE_VERSION


def loads(text: str) -> Any:
    """Strict JSON: duplicate keys and non-finite numbers are errors (EVT-02)."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate JSON key")
        return dict(pairs)

    def no_constants(name: str) -> Any:
        raise ValueError(f"non-finite number {name}")

    return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constants)


def decode_event(event: Mapping[str, Any]) -> Fact:
    return decode_fact(event)


def encode_event(fact: Fact) -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, **encode_fact(fact)}


def export_events(facts: Iterable[Fact]) -> list[dict[str, Any]]:
    """A ledger's facts in the interchange format. Derived facts (`assessment.superseded`,
    `dependency.changed`) are consequences any replay re-derives, so they are left out and the
    remaining facts are numbered in order: a ledger that carried the worked case exports exactly
    the worked case."""
    kept = [f for f in facts if not isinstance(f, DERIVED)]
    return [encode_event(replace(f, seq=n)) for n, f in enumerate(kept, start=1)]


def project(state: ReviewState) -> dict[str, Any]:
    """The current-state projection in the fixture's expected shape."""
    return {k: v for k, v in projection(state).items() if k != "statuses"}
