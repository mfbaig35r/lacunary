"""Baseline evaluation harness: a synthetic host, a scripted model and two reviewers.

Reviewers see only the matter: documents, units, questions and text. The answer key is loaded
after a run finishes and is never passed to a reviewer (VAL-01). Both reviewers use the same
scripted model, so the difference between them comes from what reached the model, not from
judgment.

The scripted model is a set of keyword rules. It is deliberately imperfect: it misses unusual
wording and flags a balanced clause, so the scorer has real false clearances and false positives
to measure.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

import lacunary as ly
from lacunary.domain import Operation, Question
from lacunary.engine import ReviewState
from lacunary.evaluation import CLEAR, AnswerKey, Finding, Scorecard, score

CORPUS = Path(__file__).resolve().parent / "corpus"


@dataclass(frozen=True)
class Snapshot:
    id: str
    manifest: ly.Manifest
    texts: Mapping[str, str]


@dataclass(frozen=True)
class Matter:
    corpus: str
    scope: ly.Scope
    families: Mapping[str, tuple[str, ...]]
    questions: Mapping[str, str]
    snapshots: tuple[Snapshot, ...]


def load_matter(path: Path) -> Matter:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Matter(
        corpus=data["corpus"],
        scope=ly.Scope(**data["scope"]),
        families={k: tuple(v) for k, v in data["families"].items()},
        questions=data["questions"],
        snapshots=tuple(
            Snapshot(s["id"], ly.decode_manifest(s["manifest"]), s["texts"])
            for s in data["snapshots"]
        ),
    )


# The host: an index over the active snapshot and a model client with a character budget.


@dataclass(frozen=True)
class Passage:
    ref: str
    text: str


@dataclass(frozen=True)
class Sent:
    full: tuple[str, ...]
    partial: tuple[str, ...]
    seen: Mapping[str, str]


class Host:
    def __init__(self, matter: Matter) -> None:
        self.matter = matter
        self.texts: dict[str, str] = {}
        self.manifest: ly.Manifest | None = None

    def activate(self, snapshot: Snapshot) -> None:
        self.manifest = snapshot.manifest
        self.texts.update(snapshot.texts)

    def search(self, query: str, subject: str, k: int) -> list[Passage]:
        """Keyword search over the subject's documents in the active snapshot."""
        assert self.manifest is not None
        docs = set(self.matter.families[subject])
        words = _words(query)
        scored = [
            (len(words & _words(self.texts[u.ref])), u.ref)
            for u in self.manifest.units
            if u.doc in docs
        ]
        ranked = sorted((s for s in scored if s[0] > 0), key=lambda s: -s[0])
        return [Passage(ref, self.texts[ref]) for _, ref in ranked[:k]]

    def fetch(self, refs: tuple[str, ...]) -> list[Passage]:
        """Exact versioned units, as a host callback would return them."""
        return [Passage(ref, self.texts[ref]) for ref in refs]


class ModelClient:
    def __init__(self) -> None:
        self.calls = 0
        self.characters = 0

    def send(self, passages: list[Passage], budget: int | None) -> Sent:
        """Pack passages in order. One that does not fit is truncated to the remaining budget."""
        self.calls += 1
        full: list[str] = []
        partial: list[str] = []
        seen: dict[str, str] = {}
        used = 0
        for p in passages:
            room = None if budget is None else budget - used
            if room is None or len(p.text) <= room:
                full.append(p.ref)
                seen[p.ref] = p.text
                used += len(p.text)
            elif room > 0:
                partial.append(p.ref)
                seen[p.ref] = p.text[:room]
                used += room
        self.characters += used
        return Sent(tuple(full), tuple(partial), seen)


RULES: dict[str, tuple[str, str, bool]] = {
    # objective: (pattern, finding code, pattern means the issue is present)
    "assignment-v1": (
        r"(?:may not|neither party may|shall not) assign\b.*\bconsent",
        "assignment_consent_required",
        True,
    ),
    "control-v1": (
        r"change of control.*terminat|terminat.*change of control",
        "coc_termination_right",
        True,
    ),
    "liability-v1": (r"\bunlimited\b|\buncapped\b", "uncapped_liability", True),
    "governing-law-v1": (r"governed by the laws of (?!england)", "unusual_governing_law", True),
    "termination-v1": (r"\bterminat", "termination_right_risk", True),
    "breach-notification-v1": (
        r"notif\w*\W+(?:\w+\W+){0,6}breach|breach\W+(?:\w+\W+){0,6}notif",
        "missing_breach_notification",
        False,
    ),
}


def judge(objective: str, seen: Mapping[str, str]) -> str | None:
    """The scripted model. None when it saw nothing to judge."""
    if not seen:
        return None
    pattern, code, present_when_found = RULES[objective]
    found = re.search(pattern, " ".join(seen.values()), re.IGNORECASE | re.DOTALL) is not None
    return code if found == present_when_found else CLEAR


# Reviewers. Each sees the session, the instrumented tools and the matter, never the answer key.


@dataclass
class Tools:
    search: Callable[[str, str, int], list[Passage]]
    ask: Callable[[list[Passage], int | None], Sent]
    conclude: Callable[[Finding], Finding]
    host: Host


class Reviewer(Protocol):
    name: str

    def configuration(self) -> dict[str, Any]: ...

    def review(self, run: ly.Session, tools: Tools, matter: Matter, first: bool) -> None: ...


@dataclass
class StaticRag:
    """Ordinary retrieval-augmented review: one pass over the questions, top-k passages packed into
    a fixed budget, never revisited after the inventory changes."""

    k: int = 2
    budget: int = 300
    name: str = "static-rag"

    def configuration(self) -> dict[str, Any]:
        return {"k": self.k, "budget_characters": self.budget, "revisits": False}

    def review(self, run: ly.Session, tools: Tools, matter: Matter, first: bool) -> None:
        if not first:
            return
        for question in _questions(tools.host):
            passages = tools.search(matter.questions[question.key], question.subject, self.k)
            if not passages:
                continue
            sent = tools.ask(passages, self.budget)
            code = judge(question.objective, sent.seen)
            if code is not None:
                tools.conclude(Finding(question.key, code, (*sent.full, *sent.partial)))


@dataclass
class CoverageGuided:
    """Follows Lacunary's next action: requests every required unit in full, answers the highest
    risk open question first and returns to anything an amendment reopens."""

    max_steps: int = 50
    name: str = "coverage-guided"
    stop_reasons: list[str] = field(default_factory=list)

    def configuration(self) -> dict[str, Any]:
        return {"planner": "next_action", "max_steps": self.max_steps, "revisits": True}

    def review(self, run: ly.Session, tools: Tools, matter: Matter, first: bool) -> None:
        previous: str | None = None
        for _ in range(self.max_steps):
            action = run.next_action()
            gap = action.gap
            if gap is None:
                self.stop_reasons.append(action.stop_reason or "")
                return
            if gap.id == previous:
                self.stop_reasons.append(f"NO_PROGRESS on {gap.id}")
                return
            previous = gap.id
            assert gap.operation in (Operation.DELIVER_UNITS, Operation.ASSESS)
            requires = run.explain(gap.question).requires
            sent = tools.ask(tools.host.fetch(requires), None)
            code = judge(gap.objective, sent.seen)
            if code is None:
                self.stop_reasons.append(f"NOTHING_TO_JUDGE on {gap.id}")
                return
            tools.conclude(Finding(gap.question, code, requires))
        self.stop_reasons.append("MAX_STEPS")


# Running and scoring.


@dataclass(frozen=True)
class Outcome:
    findings: tuple[Finding, ...]
    state: ReviewState
    efficiency: dict[str, Any]


def run_reviewer(reviewer: Reviewer, matter: Matter) -> Outcome:
    counts: Counter[str] = Counter()

    def ids(kind: str) -> str:
        counts[kind] += 1
        return f"{kind}-{counts[kind]}"

    review = ly.configure("sqlite:///:memory:", ids=ids)
    host, client = Host(matter), ModelClient()
    latest: dict[str, Finding] = {}

    @review.retrieve(refs=lambda passages: [p.ref for p in passages])
    def search(query: str, subject: str, k: int) -> list[Passage]:
        return host.search(query, subject, k)

    @review.submit(receipt=lambda call: ly.Handoff(call.response.full, call.response.partial))
    def ask(passages: list[Passage], budget: int | None) -> Sent:
        return client.send(passages, budget)

    @review.analyze(result=lambda f: ly.Assessment(f.question, f.cites))
    def conclude(finding: Finding) -> Finding:
        latest[finding.question] = finding
        return finding

    tools = Tools(search, ask, conclude, host)
    started = time.perf_counter()
    with review.session(matter.scope, actor=reviewer.name) as run:
        for index, snapshot in enumerate(matter.snapshots):
            host.activate(snapshot)
            run.publish(snapshot.manifest, snapshot.id)
            reviewer.review(run, tools, matter, first=index == 0)
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    state = review.ledger.state(matter.scope)
    health = review.health
    review.close()
    return Outcome(
        findings=tuple(latest.values()),
        state=state,
        efficiency={
            "model_calls": client.calls,
            "characters_sent": client.characters,
            "retrievals": state.activity.get("retrievals", 0),
            "answers_current_in_ledger": len(state.current),
            "answers_refused_by_ledger": health.rejected,
            "priced_cost": None,
            "elapsed_ms": elapsed_ms,
        },
    )


def evaluate(reviewer: Reviewer, matter: Matter, key: AnswerKey, date: str) -> Scorecard:
    outcome = run_reviewer(reviewer, matter)
    card = score(
        key,
        outcome.findings,
        outcome.state,
        reviewer=reviewer.name,
        date=date,
        configuration=reviewer.configuration(),
        efficiency=outcome.efficiency,
    )
    material = card.catch_rate_by_severity.get("high")
    per_catch = (
        None
        if material is None or material.numerator == 0
        else round(outcome.efficiency["model_calls"] / material.numerator, 2)
    )
    return replace(card, efficiency={**card.efficiency, "model_calls_per_high_catch": per_catch})


def _questions(host: Host) -> list[Question]:
    assert host.manifest is not None
    return list(host.manifest.questions)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3}
