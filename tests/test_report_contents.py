"""What a local report must say (UI-01) and how evaluation results are kept apart from it
(VAL-03)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

import lacunary as ly
from lacunary.application.report import attach_evaluation, render_markdown
from lacunary.evaluation import AnswerKey, Finding, Label, needs_rerun, score, to_json
from lacunary.evaluation.scoring import CLEAR
from tests.test_sdk import S1, SCOPE


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:")
    yield handle
    handle.close()


def test_report_names_every_required_part(review: ly.Review) -> None:
    with review.session(SCOPE, actor="first", run_id="run-1") as run:
        run.publish(S1, "S1")
        run.record_delivery(["U1"])
        run.record_assessment("K1", ["U1"])
    with review.session(SCOPE, actor="second", run_id="run-2") as run:
        run.record_delivery(["U2"])
        report = run.report()
        mine = run.report(actor="second")
    for part in (
        "method",
        "denominator",
        "versions",
        "exclusions",
        "current",
        "stale",
        "blocked",
        "gaps",
        "basis",
        "issues",
        "integrity",
        "cost",
        "stop_reason",
    ):
        assert part in report, part
    assert report["denominator"] == {
        "health": "qualified",
        "reasons": ["1 document unreadable or partly read"],
    }
    assert report["basis"]["actors"] == "all actors" and report["basis"]["ranker"] == "default"
    assert [a["question"] for a in report["current"]] == ["K1"]
    assert mine["current"] == [] and mine["basis"]["actors"] == "answers by second"
    assert mine["coverage"] == report["coverage"]  # the filter never changes what is counted
    assert report["issues"]["incomplete_runs"] == 0  # its own open run is not flagged
    assert report["cost"]["spend"].startswith("not recorded")
    text = render_markdown(report)
    assert "## Denominator, exclusions and issues" in text and "Order: highest risk" in text


def test_other_open_runs_are_flagged(review: ly.Review) -> None:
    abandoned = review.session(SCOPE, actor="crashed", run_id="run-crashed")
    run = abandoned.__enter__()
    run.publish(S1, "S1")  # never exits: as if the process died
    with review.session(SCOPE, actor="later", run_id="run-later") as later:
        report = later.report()
    assert report["issues"]["incomplete_runs"] == 1
    assert any("other runs have no end marker" in item for item in report["limitations"])


def test_denominator_health_says_why_it_is_qualified(review: ly.Review) -> None:
    with review.session(SCOPE, actor="a") as run:
        report = run.report()
    assert report["denominator"] == {"health": "none", "reasons": ["no inventory published"]}


KEY = AnswerKey(
    corpus="synthetic-unit",
    revision="1",
    labels=(
        Label("I1", "Q1", True, expected="ISSUE"),
        Label("C1", "Q2", False),
        Label("C2", "Q3", False),
        Label("I2", "Q4", True, expected="ISSUE"),
    ),
)


def test_abstentions_are_not_true_negatives() -> None:
    state = ly.configure("sqlite:///:memory:").ledger.state(SCOPE)
    card = score(
        KEY,
        [Finding("Q1", "ISSUE"), Finding("Q2", CLEAR)],
        state,
        reviewer="r",
        date="2026-12-22",
        configuration={"model": "m1", "prompt": "p1"},
    )
    assert card.abstentions == ("C2", "I2")
    assert card.cleared_controls == ("C1",)  # C2 was never looked at, so it is not cleared
    assert [m.issue_id for m in card.misses] == ["I2"]
    assert to_json(card)["sample"] == {
        "positives": 2,
        "negatives": 2,
        "abstentions": 2,
        "cleared_controls": 1,
    }
    empty = score(AnswerKey("none", "1", ()), [], state, reviewer="r", date="2026-12-22")
    assert empty.catch_rate.percent() is None  # zero denominators are unavailable, not 0%


def test_scorecards_name_what_forces_a_rerun() -> None:
    state = ly.configure("sqlite:///:memory:").ledger.state(SCOPE)
    card = score(
        KEY, [], state, reviewer="r", date="2026-12-22", configuration={"model": "m1", "k": 2}
    )
    assert needs_rerun(card, {"model": "m1", "k": 3}) == ()  # k is not a rerun trigger
    assert needs_rerun(card, {"model": "m2"}) == ("model",)
    assert needs_rerun(card, {"model": "m1", "detector": "d1"}) == ("detector",)


def test_evaluations_appear_only_with_their_label(review: ly.Review) -> None:
    state = review.ledger.state(SCOPE)
    card = to_json(score(KEY, [], state, reviewer="r", date="2026-12-22"))
    with review.session(SCOPE, actor="a") as run:
        report = run.report()
    assert "evaluations" not in report and "catch_rate" not in str(report)
    with pytest.raises(ValueError, match="needs date"):
        attach_evaluation(report, {**card, "date": ""})
    shown = attach_evaluation(report, card)
    [entry] = shown["evaluations"]
    assert entry["label"].endswith("Not a catch rate for this matter.")
    assert "2 planted issues and 2 controls" in entry["label"]
    assert "## Offline evaluation" in render_markdown(shown)


def test_files_written_outside_the_store_are_private(tmp_path: Path) -> None:
    from lacunary.application.packages import export_package
    from lacunary.cli import main

    url = f"sqlite:///{tmp_path / 'review.db'}"
    review = ly.configure(url)
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
    package = export_package(review.ledger.store, SCOPE, tmp_path / "package", {})
    review.close()
    out = tmp_path / "report.json"
    assert (
        main(["report", "--store", url, "--scope", "demo/synthetic/portfolio", "--out", str(out)])
        == 0
    )
    for path in [tmp_path / "review.db", out, *package.rglob("*")]:
        expected = 0o700 if path.is_dir() else 0o600
        assert path.stat().st_mode & 0o777 == expected, path
