"""Score a reviewer's findings against a labeled answer key (VAL-01..VAL-03).

The decision unit is one labeled question: a subject asked one objective. Each label is either a
planted issue or a clean control. A finding matches an issue when it is on the same question,
uses the expected finding code or an allowed alternative, and cites every necessary source. Each
finding matches at most one issue and each issue at most one finding.

Findings that are neither clearly right nor clearly wrong are not guessed at: a flag on an
issue's question with another code or thinner evidence is pending adjudication, and a flag on an
unlabeled question is missing a label. Neither counts as a true or false positive. A labeled
question the reviewer never answered is an abstention: a control nobody looked at is not a true
negative, so only explicitly cleared controls are counted as cleared. Every miss is given a cause
read from the ledger, so a miss can be traced to what the reviewer never saw.

Scorecards describe a labeled benchmark set and are kept apart from live review reports. A
scorecard goes stale when anything in `RERUN_ON` changes; `needs_rerun` names what did.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from lacunary.domain import Coverage, Ratio
from lacunary.engine import ReviewState, summarize

SCORING_REVISION = "score/1"
RERUN_ON = (
    "model",
    "prompt",
    "adapter",
    "schema",
    "splitting",
    "policy",
    "planner",
    "detector",
)
"""Configuration whose change invalidates a scorecard (VAL-03)."""
CLEAR = "clear"
"""The finding code for an explicit clearance: the reviewer says there is no issue."""


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class MissCause(StrEnum):
    """Why a planted issue was missed, from the ledger's view of its necessary sources. Assigned
    in this order of precedence."""

    BLOCKED = "blocked"
    WRONGLY_EXCLUDED = "wrongly_excluded"
    STALE = "stale"
    UNOBSERVED = "unobserved"
    PARTIAL = "partial"
    DELIVERED_BUT_MISSED = "delivered_but_missed"


@dataclass(frozen=True, slots=True)
class Label:
    issue_id: str
    question: str
    present: bool
    severity: Severity | None = None
    expected: str | None = None
    alternatives: tuple[str, ...] = ()
    necessary_sources: tuple[str, ...] = ()

    def accepts(self, code: str) -> bool:
        return code == self.expected or code in self.alternatives


@dataclass(frozen=True, slots=True)
class AnswerKey:
    corpus: str
    revision: str
    labels: tuple[Label, ...]


@dataclass(frozen=True, slots=True)
class Finding:
    """What a reviewer concluded about one question. `code` is CLEAR for an explicit clearance."""

    question: str
    code: str
    cites: tuple[str, ...] = ()

    @property
    def flag(self) -> bool:
        return self.code != CLEAR


@dataclass(frozen=True, slots=True)
class Miss:
    issue_id: str
    question: str
    severity: Severity | None
    cause: MissCause
    secondary: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Unjudged:
    question: str
    code: str
    reason: str


@dataclass(frozen=True, slots=True)
class Scorecard:
    corpus: str
    corpus_revision: str
    reviewer: str
    date: str
    configuration: Mapping[str, Any]
    positives: int
    negatives: int
    true_positives: tuple[str, ...]
    false_positives: tuple[str, ...]  # controls flagged
    misses: tuple[Miss, ...]
    cleared_positives: tuple[str, ...]
    unjudged: tuple[Unjudged, ...]
    duplicates: int
    catch_rate: Ratio
    catch_rate_by_severity: Mapping[str, Ratio]
    precision: Ratio
    false_discovery_share: Ratio
    false_positive_rate: Ratio
    false_clearance_rate: Ratio
    coverage: Mapping[str, Coverage]
    efficiency: Mapping[str, Any] = field(default_factory=dict)
    abstentions: tuple[str, ...] = ()  # labeled questions with no finding at all
    cleared_controls: tuple[str, ...] = ()  # controls explicitly cleared, not merely unanswered
    scoring_revision: str = SCORING_REVISION


def load_answer_key(path: str | Path) -> AnswerKey:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return AnswerKey(
        corpus=data["corpus"],
        revision=data["revision"],
        labels=tuple(
            Label(
                issue_id=row["issue_id"],
                question=row["question"],
                present=row["present"],
                severity=Severity(row["severity"]) if row.get("severity") else None,
                expected=row.get("expected"),
                alternatives=tuple(row.get("alternatives", ())),
                necessary_sources=tuple(row.get("necessary_sources", ())),
            )
            for row in data["labels"]
        ),
    )


def score(
    key: AnswerKey,
    findings: Sequence[Finding],
    state: ReviewState,
    *,
    reviewer: str,
    date: str,
    configuration: Mapping[str, Any] | None = None,
    efficiency: Mapping[str, Any] | None = None,
) -> Scorecard:
    unique, duplicates = _deduplicate(findings)
    used: set[int] = set()
    true_positives: list[str] = []
    false_positives: list[str] = []
    misses: list[Miss] = []
    cleared: list[str] = []
    unjudged: list[Unjudged] = []

    abstentions: list[str] = []
    cleared_controls: list[str] = []

    for label in key.labels:
        on_question = [(i, f) for i, f in enumerate(unique) if f.question == label.question]
        if not on_question:
            abstentions.append(label.issue_id)
        if not label.present:
            flags = [i for i, f in on_question if f.flag]
            used.update(flags)
            if flags:
                false_positives.append(label.issue_id)
            elif on_question:
                cleared_controls.append(label.issue_id)
            continue
        match = next(
            (
                i
                for i, f in on_question
                if i not in used
                and f.flag
                and label.accepts(f.code)
                and set(label.necessary_sources) <= set(f.cites)
            ),
            None,
        )
        if match is not None:
            used.add(match)
            true_positives.append(label.issue_id)
            continue
        secondary = []
        if any(not f.flag for _, f in on_question):
            cleared.append(label.issue_id)
            secondary.append("explicitly cleared")
        if any(f.flag for _, f in on_question):
            secondary.append("finding pending adjudication")
        misses.append(
            Miss(
                issue_id=label.issue_id,
                question=label.question,
                severity=label.severity,
                cause=diagnose(state, label),
                secondary=tuple(secondary),
            )
        )

    labeled = {label.question for label in key.labels}
    for i, finding in enumerate(unique):
        if i in used or not finding.flag:
            continue
        reason = "pending adjudication" if finding.question in labeled else "missing label"
        unjudged.append(Unjudged(finding.question, finding.code, reason))

    positives = [label for label in key.labels if label.present]
    negatives = [label for label in key.labels if not label.present]
    caught = set(true_positives)
    tp, fp = len(true_positives), len(false_positives)
    by_severity = {
        str(severity): Ratio(
            sum(1 for p in positives if p.severity is severity and p.issue_id in caught),
            sum(1 for p in positives if p.severity is severity),
        )
        for severity in Severity
        if any(p.severity is severity for p in positives)
    }
    summary = summarize(state)
    return Scorecard(
        corpus=key.corpus,
        corpus_revision=key.revision,
        reviewer=reviewer,
        date=date,
        configuration=dict(configuration or {}),
        positives=len(positives),
        negatives=len(negatives),
        true_positives=tuple(true_positives),
        false_positives=tuple(false_positives),
        misses=tuple(misses),
        cleared_positives=tuple(cleared),
        unjudged=tuple(unjudged),
        duplicates=duplicates,
        catch_rate=Ratio(tp, len(positives)),
        catch_rate_by_severity=by_severity,
        precision=Ratio(tp, tp + fp),
        false_discovery_share=Ratio(fp, tp + fp),
        false_positive_rate=Ratio(fp, len(negatives)),
        false_clearance_rate=Ratio(len(cleared), len(positives)),
        coverage={
            "delivered": summary.delivered,
            "analyzed": summary.analyzed,
            "questions": summary.questions,
        },
        efficiency=dict(efficiency or {}),
        abstentions=tuple(abstentions),
        cleared_controls=tuple(cleared_controls),
    )


def needs_rerun(card: Scorecard, configuration: Mapping[str, Any]) -> tuple[str, ...]:
    """What changed since the scorecard was produced, among the settings in `RERUN_ON`. A setting
    recorded on only one side counts as changed: an unknown is not a match."""
    return tuple(
        name
        for name in RERUN_ON
        if (name in card.configuration or name in configuration)
        and card.configuration.get(name, _MISSING) != configuration.get(name, _MISSING)
    )


_MISSING = object()


def diagnose(state: ReviewState, label: Label) -> MissCause:
    question = state.questions.get(label.question)
    if question is None:
        return MissCause.WRONGLY_EXCLUDED
    if question.blockers:
        return MissCause.BLOCKED
    if label.question in state.reopened:
        return MissCause.STALE
    sources = label.necessary_sources
    if sources and all(ref in state.delivered for ref in sources):
        return MissCause.DELIVERED_BUT_MISSED
    seen = state.retrieved | state.delivered | state.partially_delivered
    if any(ref in seen for ref in sources):
        return MissCause.PARTIAL
    return MissCause.UNOBSERVED


def _deduplicate(findings: Sequence[Finding]) -> tuple[list[Finding], int]:
    """Equivalent warnings, the same code on the same question, count once. The one citing the
    most sources is kept."""
    best: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        key = (finding.question, finding.code)
        if key not in best or len(set(finding.cites)) > len(set(best[key].cites)):
            best[key] = finding
    return list(best.values()), len(findings) - len(best)


def to_json(card: Scorecard) -> dict[str, Any]:
    def ratio(r: Ratio) -> dict[str, Any]:
        percent = r.percent()
        return {"pair": r.as_pair(), "percent": None if percent is None else str(percent)}

    return {
        "corpus": card.corpus,
        "corpus_revision": card.corpus_revision,
        "reviewer": card.reviewer,
        "date": card.date,
        "scoring_revision": card.scoring_revision,
        "configuration": dict(card.configuration),
        "sample": {
            "positives": card.positives,
            "negatives": card.negatives,
            "abstentions": len(card.abstentions),
            "cleared_controls": len(card.cleared_controls),
        },
        "catch_rate": ratio(card.catch_rate),
        "catch_rate_by_severity": {k: ratio(v) for k, v in card.catch_rate_by_severity.items()},
        "precision": ratio(card.precision),
        "false_discovery_share": ratio(card.false_discovery_share),
        "false_positive_rate": ratio(card.false_positive_rate),
        "false_clearance_rate": ratio(card.false_clearance_rate),
        "true_positives": list(card.true_positives),
        "false_positives": list(card.false_positives),
        "misses": [
            {
                "issue_id": m.issue_id,
                "question": m.question,
                "severity": None if m.severity is None else str(m.severity),
                "cause": str(m.cause),
                "secondary": list(m.secondary),
            }
            for m in card.misses
        ],
        "unjudged": [
            {"question": u.question, "code": u.code, "reason": u.reason} for u in card.unjudged
        ],
        "abstentions": list(card.abstentions),
        "cleared_controls": list(card.cleared_controls),
        "duplicates": card.duplicates,
        "coverage": {
            name: {"count": c.count.as_pair(), "weight": c.weight.as_pair()}
            for name, c in card.coverage.items()
        },
        "efficiency": dict(card.efficiency),
    }


def render_markdown(cards: Sequence[Scorecard]) -> str:
    """A side-by-side comparison of reviewers scored on the same answer key."""
    first = cards[0]
    lines = [
        f"# Evaluation: {first.corpus} (revision {first.corpus_revision})",
        "",
        f"Scored {first.date} with {first.scoring_revision} on {first.positives} planted issues "
        f"and {first.negatives} clean controls. Synthetic labeled set; these figures describe this "
        "set only and are not a catch rate for any live matter.",
        "",
        "| Metric | " + " | ".join(c.reviewer for c in cards) + " |",
        "| --- |" + " --- |" * len(cards),
    ]
    rows: list[tuple[str, Any]] = [
        ("Catch rate", lambda c: _cell(c.catch_rate)),
        *[
            (f"Catch rate, {s} severity", lambda c, s=s: _cell(c.catch_rate_by_severity.get(s)))
            for s in first.catch_rate_by_severity
        ],
        ("Precision", lambda c: _cell(c.precision)),
        ("False discovery share", lambda c: _cell(c.false_discovery_share)),
        ("False positive rate", lambda c: _cell(c.false_positive_rate)),
        ("False clearance rate", lambda c: _cell(c.false_clearance_rate)),
        ("Questions answered (ledger)", lambda c: _pair(c.coverage["questions"].count)),
        ("Units delivered in full", lambda c: _pair(c.coverage["delivered"].count)),
        ("Unjudged findings", lambda c: str(len(c.unjudged))),
        ("Abstentions (no answer)", lambda c: str(len(c.abstentions))),
        ("Controls explicitly cleared", lambda c: f"{len(c.cleared_controls)}/{c.negatives}"),
    ]
    for name in first.efficiency:
        rows.append(
            (name.replace("_", " ").capitalize(), lambda c, n=name: _value(c.efficiency.get(n)))
        )
    lines += [f"| {name} | " + " | ".join(cell(c) for c in cards) + " |" for name, cell in rows]
    for card in cards:
        lines += ["", f"## {card.reviewer}: misses", ""]
        if not card.misses:
            lines.append("None.")
        for miss in card.misses:
            extra = f" ({'; '.join(miss.secondary)})" if miss.secondary else ""
            lines.append(
                f"- {miss.issue_id} on {miss.question}, {miss.severity}: {miss.cause}{extra}"
            )
        if card.false_positives:
            lines.append(f"- False positives on controls: {', '.join(card.false_positives)}")
    lines.append("")
    return "\n".join(lines)


def _cell(ratio: Ratio | None) -> str:
    if ratio is None:
        return "n/a"
    percent = ratio.percent()
    shown = "unavailable" if percent is None else f"{percent}%"
    return f"{ratio.numerator}/{ratio.denominator} ({shown})"


def _value(value: Any) -> str:
    return "n/a" if value is None else str(value)


def _pair(ratio: Ratio) -> str:
    return f"{ratio.numerator}/{ratio.denominator}"
