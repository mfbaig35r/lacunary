"""Validate stored or exported facts against the `fact/1` contract (EVT-02).

Typed facts built in Python are already well formed; this guards the paths where JSON arrives
from outside, such as an import or a hand-edited export. Parse with `interchange.loads`, which
refuses duplicate keys and non-finite numbers, then validate here. Requires the optional
`jsonschema` dependency: `pip install "lacunary[contracts]"`.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any

from lacunary.domain import ErrorCode, Fact, Rejected
from lacunary.domain.codec import decode_fact

SCHEMA_ID = "https://lacunary.dev/contracts/fact/1"
INSTALL = 'Contract validation needs the "contracts" extra: pip install "lacunary[contracts]"'


def schema() -> dict[str, Any]:
    text = resources.files("lacunary.contracts").joinpath("fact.schema.json").read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


def validate_record(record: Any) -> None:
    """Raise `Rejected` with code SCHEMA and the failing path if `record` breaks the contract.
    The contract has no fractional quantities, so any float is refused, even 6.0: it would not
    round-trip to the same canonical bytes."""
    event_id = record.get("event_id") if isinstance(record, dict) else None
    floating = _first_float(record, "")
    if floating is not None:
        raise Rejected(ErrorCode.SCHEMA, event_id, f"{floating or 'record'}: not an integer")
    validators = _validators()
    kind = record.get("event_type") if isinstance(record, dict) else None
    if kind not in validators:
        raise Rejected(ErrorCode.SCHEMA, event_id, "event_type: not a fact/1 event type")
    error = next(iter(validators[kind].iter_errors(record)), None)
    if error is None:
        return
    # Name the place and the rule, never the value: rejection reasons are stored (GOV-01).
    where = "/".join(str(p) for p in error.absolute_path) or "record"
    raise Rejected(ErrorCode.SCHEMA, event_id, f"{where}: violates {error.validator}")


def _first_float(value: Any, path: str) -> str | None:
    if isinstance(value, float):
        return path
    children: Any = (
        value.items()
        if isinstance(value, dict)
        else enumerate(value)
        if isinstance(value, list)
        else ()
    )
    for key, child in children:
        found = _first_float(child, f"{path}/{key}".lstrip("/"))
        if found is not None:
            return found
    return None


def decode_record(record: Any) -> Fact:
    validate_record(record)
    return decode_fact(record)


@cache
def _validators() -> dict[str, Any]:
    """One validator per event type, so an error points at the field that broke the rule."""
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise ImportError(INSTALL) from exc
    contract = schema()
    Draft202012Validator.check_schema(contract)
    validators = {}
    for branch in contract["oneOf"]:
        kind = branch["properties"]["event_type"]["const"]
        validators[kind] = Draft202012Validator(
            {"$schema": contract["$schema"], "$defs": contract["$defs"], **branch}
        )
    return validators
