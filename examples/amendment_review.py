"""The worked amendment review (specification section 09), end to end through the SDK.

A toy host, made of an index, a model client that truncates to a budget and an answer parser, is
instrumented with decorators in controlled mode. The script prints the report after the amendment
and at the end, then checks the outcome against `fixtures/expected.json`. It needs no network,
model or credentials.

    python examples/amendment_review.py [path/to/review.db]
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lacunary as ly
from lacunary.adapters.interchange import project

ROOT = Path(__file__).resolve().parents[1]
EVENTS = json.loads((ROOT / "fixtures" / "amendment.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "fixtures" / "expected.json").read_text(encoding="utf-8"))
SCOPE = ly.Scope("demo", "synthetic", "portfolio")
BASE = ly.decode_manifest(EVENTS[0]["payload"])  # D1, D2@a, unparsed scan D3
AMENDED = ly.decode_manifest(EVENTS[6]["payload"])  # D2@b replaces U3a with U3b


# The host's existing code. Lacunary never changes these bodies.


@dataclass
class Passage:
    source_ref: str
    text: str


class Index:
    def __init__(self) -> None:
        self.passages = {
            "U1": "Neither party may assign this agreement without consent.",
            "U2": "A change of control of the customer requires notice.",
            "U3a": "Amendment 1. " + "The change-of-control notice period is sixty days. " * 4,
        }

    async def search(self, query: str) -> list[Passage]:
        return [Passage(ref, text) for ref, text in self.passages.items()]


class Model:
    """Packs passages until the character budget runs out and reports what it actually sent."""

    async def send(self, passages: list[Passage], budget: int) -> dict[str, Any]:
        full, partial, used = [], [], 0
        for passage in passages:
            if used + len(passage.text) <= budget:
                full.append(passage.source_ref)
                used += len(passage.text)
            elif used < budget:
                partial.append(passage.source_ref)
                used = budget
        return {"sent_full": full, "sent_partial": partial, "text": "synthetic model output"}


# Instrumentation: three decorators and three small extractors.

review = ly.configure(
    f"sqlite:///{sys.argv[1] if len(sys.argv) > 1 else Path(tempfile.mkdtemp()) / 'review.db'}",
    mode="controlled",
)
index, model = Index(), Model()


@review.retrieve(refs=lambda passages: [p.source_ref for p in passages])
async def search(query: str) -> list[Passage]:
    return await index.search(query)


@review.submit(
    receipt=lambda call: ly.Handoff(call.response["sent_full"], call.response["sent_partial"])
)
async def ask(passages: list[Passage], budget: int = 400) -> dict[str, Any]:
    return await model.send(passages, budget)


@review.analyze(result=lambda answer: ly.Assessment(answer["question"], answer["relied_on"]))
async def answer(question: str, relied_on: list[str]) -> dict[str, Any]:
    return {"question": question, "relied_on": relied_on, "conclusion": "synthetic"}


async def main() -> int:
    async with review.session(SCOPE, actor="example-reviewer") as run:
        await run.publish(BASE, "S1")
        passages = await search("assignment and change of control")
        await ask(passages, budget=150)  # U1 and U2 fit; the amendment is truncated
        await answer("K1", ["U1"])
        await ask([p for p in passages if p.source_ref == "U3a"])
        await answer("K2", ["U2", "U3a"])

        await run.publish(AMENDED, "S2")
        index.passages["U3b"] = index.passages.pop("U3a").replace("sixty", "ninety")
        after_amendment = await run.report_markdown()
        action = await run.next_action()

        # A manual planning loop: Lacunary recommends each step, this host decides and runs it.
        # Missing units are fetched by exact version and delivered directly, not retrieved.
        for gap in run.plan(max_steps=10):
            if gap.missing_units:
                await ask([Passage(ref, index.passages[ref]) for ref in gap.missing_units])
            else:
                await answer(gap.question, list(gap.reusable_units))
        final = await run.report_markdown()
        state = review.ledger.state(SCOPE)

    print(after_amendment, "\n---\n", final, sep="")
    return _check(action, state)


def _check(action: Any, state: Any) -> int:
    problems = []
    if action.gap is None or (action.gap.question, action.gap.missing_units) != ("K2", ("U3b",)):
        problems.append(f"after the amendment, expected K2 needing U3b, got {action.gap}")
    if _comparable(project(state)) != _comparable(EXPECTED[-1]):
        problems.append("final coverage differs from fixtures/expected.json")
    if state.open_calls:
        problems.append(f"{len(state.open_calls)} calls left unresolved")
    for problem in problems:
        print(f"CHECK FAILED: {problem}", file=sys.stderr)
    if not problems:
        print("CHECK PASSED: matches the published worked case.", file=sys.stderr)
    return 1 if problems else 0


def _comparable(projection: dict[str, Any]) -> dict[str, Any]:
    """Positions and assessment IDs depend on how the run was recorded; the answers do not."""
    return {**projection, "seq": None, "current": sorted(projection["current"])}


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    finally:
        review.close()
