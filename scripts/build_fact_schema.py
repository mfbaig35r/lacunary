"""Generate src/lacunary/contracts/fact.schema.json, the fact/1 contract (EVT-02).

The generated file is committed; tests/test_contract.py fails if it differs from this script's
output, so change the contract here and rerun:

    uv run python scripts/build_fact_schema.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TARGET = Path(__file__).resolve().parents[1] / "src" / "lacunary" / "contracts" / "fact.schema.json"

ID = {"$ref": "#/$defs/id"}
TEXT = {"$ref": "#/$defs/text"}
INT = {"type": "integer", "minimum": 0, "maximum": 9007199254740991}
BOOL = {"type": "boolean"}
WEIGHT = {"$ref": "#/$defs/weight"}


def arr(item: Any, **kw: Any) -> dict[str, Any]:
    return {"type": "array", "items": item, "maxItems": 100000, **kw}


def ids() -> dict[str, Any]:
    return arr(ID, uniqueItems=True)


def obj(required: dict[str, Any], optional: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {**required, **(optional or {})},
        "required": list(required),
        "additionalProperties": False,
    }


def nullable(schema: Any) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


DEFS = {
    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$"},
    "snapshot": {"type": "string", "pattern": "^(:unbound|[A-Za-z0-9_-]{1,128})$"},
    "text": {"type": "string", "minLength": 1, "maxLength": 2000},
    "weight": {"type": "integer", "minimum": 0, "maximum": 1000000},
    "scope": obj({"tenant": ID, "matter": ID, "collection": ID}),
    "span": obj({"document": ID, "rev": ID, "start": INT, "end": INT}),
    "document": obj(
        {"id": ID, "rev": ID, "state": {"enum": ["parsed", "partial", "unparsed"]}},
        {
            "unmapped": arr(TEXT),
            "length": INT,
            "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "text_rev": ID,
            "segmentation_rev": ID,
        },
    ),
    "unit": obj(
        {"ref": ID, "doc": ID, "rev": ID},
        {"weight": WEIGHT, "weight_basis": TEXT, "start": INT, "end": INT, "locator": TEXT},
    ),
    "question": obj(
        {"id": ID, "subject": ID, "objective": ID, "requires": ids(), "blocked_by": ids()},
        {
            "weight": WEIGHT,
            "weight_basis": TEXT,
            "category": TEXT,
            "applicability": {"enum": ["applicable", "inapplicable", "unknown"]},
            "applicability_reason": TEXT,
        },
    ),
    "exclusion": obj(
        {"document": ID, "reason": TEXT, "actor": TEXT, "decided_at": TEXT},
        {"expires": TEXT, "weight": WEIGHT},
    ),
    "expected": obj({"id": ID, "description": TEXT}),
    "family": obj({"id": ID, "members": ids()}),
    "rule": obj({"document": ID, "affects": ids(), "reviewed_by": TEXT}),
    "check": obj({"name": TEXT, "passed": BOOL, "sample": INT}, {"detail": TEXT}),
}

MEMBERSHIP = {
    "completeness": {"enum": ["unknown", "partial", "complete"]},
    "watermark": TEXT,
    "exclusions": arr({"$ref": "#/$defs/exclusion"}),
    "expected": arr({"$ref": "#/$defs/expected"}),
    "unenumerated": arr(TEXT),
    "families": arr({"$ref": "#/$defs/family"}),
    "rules": arr({"$ref": "#/$defs/rule"}),
    "checks": arr({"$ref": "#/$defs/check"}),
}
DEFS["manifest"] = obj(
    {
        "documents": arr({"$ref": "#/$defs/document"}),
        "units": arr({"$ref": "#/$defs/unit"}),
        "questions": arr({"$ref": "#/$defs/question"}),
    },
    MEMBERSHIP,
)
DEFS["delta"] = obj(
    {},
    {
        "remove_documents": ids(),
        "upsert_documents": arr({"$ref": "#/$defs/document"}),
        "remove_units": ids(),
        "upsert_units": arr({"$ref": "#/$defs/unit"}),
        "remove_questions": ids(),
        "upsert_questions": arr({"$ref": "#/$defs/question"}),
        **MEMBERSHIP,
    },
)

REFS = {"refs": ids()}
SPANS = {"spans": arr({"$ref": "#/$defs/span"})}
PAYLOADS = {
    "manifest.published": {"$ref": "#/$defs/manifest"},
    "manifest.revised": obj({"base": ID, "delta": {"$ref": "#/$defs/delta"}}),
    "retrieval.recorded": obj(REFS, {**SPANS, "cache": TEXT}),
    "selection.recorded": obj(REFS, {**SPANS, "stage": TEXT, "cache": TEXT}),
    "delivery.recorded": obj(
        {"boundary": TEXT, "ack": {"const": True}, "full": ids(), "partial": ids()},
        {**SPANS, "verified": BOOL},
    ),
    "assessment.recorded": obj(
        {
            "assessment_id": ID,
            "question": ID,
            "disposition": {"enum": ["present", "absent"]},
            "evidence": arr(obj({"unit": ID, "delivery": ID}), minItems=1),
        },
        {
            "upstream": ids(),
            "actor": TEXT,
            "role": TEXT,
            "evidence_policy": TEXT,
            "conclusion": TEXT,
            "adverse": BOOL,
            "model": TEXT,
            "prompt": TEXT,
            "run_id": ID,
            "supersedes": ID,
            "cache": TEXT,
            "absence": obj(
                {"expected": TEXT, "rule": TEXT, "documents": ids()}, {"exceptions": arr(TEXT)}
            ),
        },
    ),
    "adjudication.recorded": obj({"question": ID, "chosen": ID, "rationale": TEXT, "actor": TEXT}),
    "call.started": obj(
        {"call_id": ID, "operation": ID, "target": TEXT},
        {
            "parent": nullable(ID),
            "logical": ID,
            "root": ID,
            "attempt": {"type": "integer", "minimum": 1, "maximum": 1000},
            "parameters": TEXT,
            "model": TEXT,
        },
    ),
    "call.ended": obj(
        {"call_id": ID, "status": {"enum": ["ok", "error", "cancelled", "abandoned", "unknown"]}},
        {"error_class": nullable(TEXT), "returned": INT, "truncated": BOOL, "cache": TEXT},
    ),
    "capture.degraded": obj({"reason": TEXT}, {"missing": arr(TEXT)}),
    "inventory.refresh_failed": obj({"reason": TEXT}, {"watermark": TEXT}),
    "run.started": obj(
        {
            "run_id": ID,
            "actor": TEXT,
            "role": TEXT,
            "config_digest": TEXT,
            "versions_digest": TEXT,
        }
    ),
    "run.ended": obj({"run_id": ID, "status": {"enum": ["complete", "error"]}}, {"pending": INT}),
    "impact.reviewed": obj(
        {"cause": ID, "keep": arr(ID), "reopen": arr(ID), "rationale": TEXT}, {"actor": TEXT}
    ),
    "assessment.superseded": obj(
        {
            "cause": ID,
            "question": ID,
            "prior": ID,
            "by": ID,
            "outcome": {"enum": ["superseded", "replaced", "conflict", "adjudicated"]},
            "path": arr(TEXT),
        }
    ),
    "dependency.changed": obj(
        {
            "cause": ID,
            "question": ID,
            "prior": ID,
            "codes": arr(ID),
            "path": arr(TEXT),
            "to_snapshot": {"$ref": "#/$defs/snapshot"},
        },
        {
            "from_snapshot": {"$ref": "#/$defs/snapshot"},
            "removed_units": arr(ID),
            "added_units": arr(ID),
        },
    ),
    "capture.reconciled": obj(
        {"degraded": ID, "outcome": {"enum": ["recovered", "lost"]}, "proof": TEXT}
    ),
    "plan.recorded": obj(
        {"started_seq": INT, "policy": TEXT, "gaps": arr(ID), "steps": INT, "stop_reason": TEXT}
    ),
}
HEADER = {
    "scope": {"$ref": "#/$defs/scope"},
    "seq": {"type": "integer", "minimum": 1, "maximum": 9007199254740991},
    "snapshot": {"$ref": "#/$defs/snapshot"},
    "event_id": ID,
}
VERSION = {"family_version": {"type": "string", "pattern": "^[0-9]{1,3}\\.[0-9]{1,3}$"}}


def schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://lacunary.dev/contracts/fact/1",
        "title": "Lacunary fact, version 1",
        "description": (
            "One committed fact as the ledger stores and exports it. Text, prompts and model "
            "output never appear: only references, offsets, digests and reason codes."
        ),
        "oneOf": [
            obj({**HEADER, "event_type": {"const": kind}, "payload": payload}, VERSION)
            for kind, payload in PAYLOADS.items()
        ],
        "$defs": DEFS,
    }


def render() -> str:
    return json.dumps(schema(), indent=2) + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf-8")
    print(f"wrote {TARGET}")
