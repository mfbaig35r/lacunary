"""Scoring, miss diagnosis and the baseline evaluation on the synthetic portfolio."""

from __future__ import annotations

import builtins
import copy
import json
import pathlib
from typing import Any

import pytest

from evaluation.harness import (
    CORPUS,
    CoverageGuided,
    StaticRag,
    evaluate,
    load_matter,
    run_reviewer,
)
from lacunary.domain import Ratio
from lacunary.engine import ReviewState
from lacunary.evaluation import (
    CLEAR,
    AnswerKey,
    Finding,
    Label,
    MissCause,
    Severity,
    diagnose,
    load_answer_key,
    render_markdown,
    score,
    to_json,
)
from tests.support import EVENTS, run, state_at

PORTFOLIO = CORPUS / "portfolio-v1"
DATE = "2026-12-21"

KEY = AnswerKey(
    corpus="unit",
    revision="1",
    labels=(
        Label("I1", "K1", True, Severity.MEDIUM, "consent", ("approval",), ("U1",)),
        Label("I2", "K2", True, Severity.HIGH, "termination", (), ("U2", "U3b")),
        Label("C1", "K6", False),
    ),
)


def _score(findings: list[Finding], state: ReviewState | None = None) -> Any:
    return score(KEY, findings, state or state_at(9), reviewer="unit", date=DATE)


def test_a_finding_needs_the_right_code_and_every_necessary_source() -> None:
    card = _score([Finding("K1", "approval", ("U1", "U9")), Finding("K2", "termination", ("U2",))])
    assert card.true_positives == ("I1",)
    assert [m.issue_id for m in card.misses] == ["I2"]
    assert card.misses[0].secondary == ("finding pending adjudication",)
    assert [(u.question, u.reason) for u in card.unjudged] == [("K2", "pending adjudication")]
    assert card.precision == Ratio(1, 1)


def test_equivalent_warnings_count_once() -> None:
    card = _score([Finding("K1", "consent", ("U1",)), Finding("K1", "consent", ("U1",))])
    assert (card.true_positives, card.duplicates) == (("I1",), 1)


def test_flagged_control_is_a_false_positive_and_a_clear_one_is_not() -> None:
    flagged = _score([Finding("K6", "odd_law", ("U5",))])
    cleared = _score([Finding("K6", CLEAR, ("U5",))])
    assert flagged.false_positives == ("C1",) and flagged.false_positive_rate == Ratio(1, 1)
    assert cleared.false_positives == () and cleared.false_positive_rate == Ratio(0, 1)


def test_clearing_a_planted_issue_is_a_false_clearance() -> None:
    card = _score([Finding("K2", CLEAR, ("U2", "U3b"))])
    assert card.cleared_positives == ("I2",)
    assert card.false_clearance_rate == Ratio(1, 2)


def test_flag_on_an_unlabeled_question_is_unjudged_not_false() -> None:
    card = _score([Finding("K8", "missing_clause", ("U9",))])
    assert card.false_positives == ()
    assert [(u.question, u.reason) for u in card.unjudged] == [("K8", "missing label")]


def test_t29_silent_reviewer_has_undefined_precision_and_zero_recall() -> None:
    card = _score([])
    assert card.precision.percent() is None
    assert card.false_discovery_share.percent() is None
    assert card.catch_rate == Ratio(0, 2)
    assert "0/0 (unavailable)" in render_markdown([card])


@pytest.mark.parametrize(
    ("state", "label", "cause"),
    [
        (lambda: state_at(9), Label("x", "K9", True), MissCause.WRONGLY_EXCLUDED),
        (lambda: state_at(9), Label("x", "K3", True), MissCause.BLOCKED),
        (
            lambda: state_at(7),
            Label("x", "K2", True, necessary_sources=("U2", "U3b")),
            MissCause.STALE,
        ),
        (
            lambda: state_at(1),
            Label("x", "K1", True, necessary_sources=("U1",)),
            MissCause.UNOBSERVED,
        ),
        (lambda: state_at(2), Label("x", "K1", True, necessary_sources=("U1",)), MissCause.PARTIAL),
        (
            lambda: state_at(3),
            Label("x", "K1", True, necessary_sources=("U1",)),
            MissCause.DELIVERED_BUT_MISSED,
        ),
    ],
)
def test_miss_causes_come_from_the_ledger(state: Any, label: Label, cause: MissCause) -> None:
    assert diagnose(state(), label) is cause


def test_a_truncated_delivery_alone_is_a_partial_observation() -> None:
    delivery = copy.deepcopy(EVENTS[2])
    delivery["seq"] = 2
    state = run([EVENTS[0], delivery])
    assert "U3a" not in state.retrieved
    assert diagnose(state, Label("x", "K2", True, necessary_sources=("U3a",))) is MissCause.PARTIAL


def test_corpus_keeps_labels_out_of_the_reviewer_inputs() -> None:
    matter_text = (PORTFOLIO / "matter.json").read_text()
    for word in ("issue_id", "expected", "severity", "necessary_sources", "present"):
        assert f'"{word}"' not in matter_text
    matter = load_matter(PORTFOLIO / "matter.json")
    final = {q.key for q in matter.snapshots[-1].manifest.questions}
    assert {
        label.question for label in load_answer_key(PORTFOLIO / "answer_key.json").labels
    } <= final


def test_reviewers_read_no_files_while_reviewing(monkeypatch: pytest.MonkeyPatch) -> None:
    matter = load_matter(PORTFOLIO / "matter.json")
    opened: list[str] = []
    real_open = builtins.open

    def spy(file: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(pathlib.Path, "read_text", lambda self, *a, **k: opened.append(str(self)))
    run_reviewer(StaticRag(), matter)
    run_reviewer(CoverageGuided(), matter)
    assert not [path for path in opened if str(CORPUS) in path]  # no corpus or answer key


def _baseline() -> dict[str, dict[str, Any]]:
    matter = load_matter(PORTFOLIO / "matter.json")
    key = load_answer_key(PORTFOLIO / "answer_key.json")
    cards = [to_json(evaluate(r, matter, key, DATE)) for r in (StaticRag(), CoverageGuided())]
    return {card["reviewer"]: card for card in cards}


def test_baseline_static_rag() -> None:
    card = _baseline()["static-rag"]
    assert card["catch_rate"]["pair"] == [1, 6]
    assert card["catch_rate_by_severity"]["high"]["pair"] == [0, 4]
    assert card["precision"]["pair"] == [1, 2]
    assert card["false_clearance_rate"]["pair"] == [3, 6]
    assert {m["issue_id"]: m["cause"] for m in card["misses"]} == {
        "I2-superseding-amendment": "stale",
        "I3-unreadable-scan": "blocked",
        "I4-unusual-wording": "unobserved",
        "I5-misleading-snippet": "partial",
        "I6-missing-clause": "partial",
    }
    assert card["false_positives"] == ["C2-mutual-convenience-termination"]
    assert card["efficiency"]["answers_current_in_ledger"] == 0


def test_baseline_coverage_guided() -> None:
    card = _baseline()["coverage-guided"]
    assert card["catch_rate"]["pair"] == [4, 6]
    assert card["catch_rate_by_severity"]["high"]["pair"] == [3, 4]
    assert card["precision"]["pair"] == [4, 5]
    assert card["false_clearance_rate"]["pair"] == [1, 6]
    assert {m["issue_id"]: m["cause"] for m in card["misses"]} == {
        "I3-unreadable-scan": "blocked",
        "I4-unusual-wording": "delivered_but_missed",
    }
    assert card["coverage"]["delivered"]["count"] == [10, 10]
    assert card["efficiency"]["answers_refused_by_ledger"] == 0


def test_baseline_scorecards_are_reproducible() -> None:
    def stable(cards: dict[str, dict[str, Any]]) -> str:
        for card in cards.values():
            card["efficiency"].pop("elapsed_ms")
        return json.dumps(cards, sort_keys=True)

    assert stable(_baseline()) == stable(_baseline())
