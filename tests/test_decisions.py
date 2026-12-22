"""Decision records stay tied to the code: every test a record cites must exist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.support import ROOT

RECORDS = sorted((ROOT / "docs" / "decisions").glob("[0-9][0-9][0-9][0-9]-*.md"))
CITATION = re.compile(r"`(tests/[\w/]+\.py)(?:::(\w+))?(?:\[[^\]]*\])?`")


@pytest.mark.parametrize("record", RECORDS, ids=[r.stem for r in RECORDS])
def test_record_cites_existing_tests(record: Path) -> None:
    text = record.read_text(encoding="utf-8")
    for field in ("- Status:", "- Effective:", "- Requirements:", "## Decision", "## Tests"):
        assert field in text, f"{record} lacks {field}"
    tests = text.split("## Tests", 1)[1]
    cited = CITATION.findall(tests)
    assert cited, f"{record} cites no tests"
    for path, name in cited:
        source = (ROOT / path).read_text(encoding="utf-8")
        assert not name or f"def {name}(" in source, f"{record} cites missing {path}::{name}"


def test_index_lists_every_record() -> None:
    index = (ROOT / "docs" / "decisions" / "README.md").read_text(encoding="utf-8")
    assert all(f"({record.name})" in index for record in RECORDS)
