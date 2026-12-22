"""Saved counterexamples replay forever (TST-01)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lacunary.domain import Rejected
from tests.support import INPUT_VERSION, REGRESSIONS, oracle, replay

CASES = sorted(REGRESSIONS.glob("*.json"))


def _outcome(events: list[Any]) -> list[Any]:
    try:
        return ["ok", replay(events)]
    except Rejected as exc:
        return ["rejected", str(exc.code)]


@pytest.mark.parametrize("path", CASES, ids=[c.stem for c in CASES])
def test_saved_case_keeps_its_outcome(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))
    assert case["input_version"] == INPUT_VERSION
    assert _outcome(case["events"]) == case["expected"]
    assert case["expected"] == ["ok", oracle().replay(case["events"])] or (
        case["expected"][0] == "rejected"
    )


def test_there_is_at_least_one_saved_case() -> None:
    assert CASES
