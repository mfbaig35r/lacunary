"""The rest of the gate A fact catalog: selection, capture degradation, per-objective coverage and
the assessment and call fields (CAT-01, MET-02, EVD-01, EVD-02, DEC-02, test T06)."""

from __future__ import annotations

from typing import Any

import pytest

import lacunary as ly
from lacunary.application import build_report, render_markdown
from lacunary.domain import (
    CallEnded,
    CallStarted,
    CallStatus,
    CaptureDegraded,
    CaptureReconciled,
    ErrorCode,
    Rejected,
    SelectionRecorded,
)
from lacunary.domain.codec import decode_fact, encode_fact
from lacunary.engine import objective_coverage

SCOPE = ly.Scope("t", "m", "c")
UNITS = [f"U{i:03}" for i in range(100)]


def portfolio(completeness: str = "complete") -> ly.Manifest:
    return ly.decode_manifest(
        {
            "completeness": completeness,
            "documents": [{"id": "D1", "rev": "a", "state": "parsed"}],
            "units": [{"ref": u, "doc": "D1", "rev": "a", "weight": 1} for u in UNITS],
            "questions": [
                {
                    "id": f"K{i}",
                    "subject": "F1",
                    "objective": "assignment" if i < 3 else "liability",
                    "requires": [UNITS[i]],
                    "blocked_by": [],
                    "weight": 1,
                }
                for i in range(5)
            ],
        }
    )


class Pipeline:
    """Retrieve 100 candidates, keep 20, send 8 complete, answer 3."""

    def __init__(self, review: ly.Review) -> None:
        @review.retrieve(refs=lambda rows: rows, params=lambda query: f"query#{len(query)}")
        def search(query: str) -> list[str]:
            return list(UNITS)

        @review.select(refs=lambda rows: rows, stage="rerank")
        def rerank(rows: list[str]) -> list[str]:
            return rows[:20]

        @review.submit(
            receipt=lambda call: ly.Handoff(full=call.args[0][:8], partial=call.args[0][8:9]),
            model="model-2026-10",
        )
        def ask(rows: list[str]) -> str:
            return "ok"

        @review.analyze(
            result=lambda key: ly.Assessment(key, [UNITS[int(key[1:])]], conclusion=f"row-{key}"),
            model="model-2026-10",
            prompt="assess-v3",
        )
        def answer(key: str) -> str:
            return key

        self.search, self.rerank, self.ask, self.answer = search, rerank, ask, answer

    def run(self) -> None:
        self.ask(self.rerank(self.search("change of control")))
        for key in ("K0", "K1", "K2"):
            self.answer(key)


def test_t06_each_stage_counts_distinct_units_and_repeats_add_only_activity() -> None:
    review = ly.configure("sqlite:///:memory:")
    pipeline = Pipeline(review)
    with review.session(SCOPE, actor="reviewer-1", role="reviewer") as run:
        run.publish(portfolio(), "S1")
        pipeline.run()
        first = run.coverage()
        pipeline.run()
        second = run.coverage()
    pairs = [first.retrieved, first.selected, first.delivered, first.analyzed]
    assert [p.count.as_pair() for p in pairs] == [[100, 100], [20, 100], [8, 100], [3, 100]]
    assert (second.retrieved, second.selected, second.delivered, second.analyzed) == tuple(pairs)
    assert second.activity["retrievals"] == 2 * first.activity["retrievals"]
    review.close()


def test_selection_is_not_delivery() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(), "S1")
        run.record_selection(UNITS[:5], stage="prompt")
        summary = run.coverage()
    assert summary.selected.count.as_pair() == [5, 100]
    assert summary.delivered.count.as_pair() == [0, 100]
    review.close()


def test_answers_carry_trusted_context_and_revisions() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="reviewer-1", role="reviewer") as run:
        run.publish(portfolio(), "S1")
        Pipeline(review).run()
    state = review.ledger.state(SCOPE)
    record = state.assessments[state.current["K0"]]
    assert (record.actor, record.role) == ("reviewer-1", "reviewer")
    assert (record.model, record.prompt, record.conclusion) == (
        "model-2026-10",
        "assess-v3",
        "row-K0",
    )
    review.close()


def test_an_adverse_finding_counts_as_analyzed_and_stays_open_for_remediation() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="reviewer-1", role="reviewer") as run:
        run.publish(portfolio(), "S1")
        run.record_delivery(UNITS[:1])
        run.record(run.answer(ly.Assessment("K0", [UNITS[0]], adverse=True)))
        summary = run.coverage()
        text = run.report_markdown()
    assert summary.questions.count.as_pair() == [1, 5]
    assert summary.adverse == ("K0",)
    assert "issue found, remediation open" in text
    review.close()


def test_controlled_calls_record_parameters_model_and_outcome() -> None:
    review = ly.configure("sqlite:///:memory:", mode="controlled")
    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(), "S1")
        Pipeline(review).run()
    facts = review.ledger.facts(SCOPE)
    starts = {f.operation: f for f in facts if isinstance(f, CallStarted)}
    ends = {f.call_id: f for f in facts if isinstance(f, CallEnded)}
    assert starts["retrieve"].parameters == "query#17"
    assert starts["submit"].model == "model-2026-10"
    submit_end = ends[starts["submit"].call_id]
    assert (submit_end.returned, submit_end.truncated) == (9, True)
    assert ends[starts["retrieve"].call_id].returned == 100
    review.close()


def test_observe_failure_leaves_a_marker_that_reconciliation_closes() -> None:
    review = ly.configure("sqlite:///:memory:")

    @review.retrieve(refs=lambda rows: rows)
    def search() -> list[str]:
        return ["U999"]

    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(), "S1")
        search()
        [marker] = run.open_degradations()
        report = run.report()
        assert report["limitations"][0].startswith("Capture is degraded: 1 unreconciled")
        assert "Capture problems awaiting reconciliation" in render_markdown(report)
        run.reconcile_capture(marker.event_id, "lost", "host access log 2026-12-21")
        assert run.open_degradations() == ()
        assert not any("degraded" in item for item in run.report()["limitations"])
    review.close()


@pytest.mark.parametrize(
    ("degraded", "outcome", "code"),
    [("nope", "lost", ErrorCode.UNKNOWN_DEGRADATION), (None, "maybe", ErrorCode.SCHEMA)],
)
def test_reconciliation_must_name_an_open_marker_and_an_outcome(
    degraded: str | None, outcome: str, code: ErrorCode
) -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(), "S1")
        run.record(run.capture_degraded("store was read-only", ["call c-1"]))
        target = degraded or run.open_degradations()[0].event_id
        with pytest.raises(Rejected) as rejected:
            run.reconcile_capture(target, outcome, "proof")
    assert rejected.value.code is code
    review.close()


def test_per_objective_coverage_restricts_both_sides_and_states_the_mapping() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(), "S1")
        run.record_delivery(UNITS[:2])
        state = review.ledger.state(SCOPE)
    by_objective = objective_coverage(state)
    assignment = by_objective["assignment"]
    assert assignment.units == tuple(UNITS[:3])
    assert assignment.delivered.count.as_pair() == [2, 3]
    assert assignment.mapping_complete
    assert by_objective["liability"].delivered.count.as_pair() == [0, 2]
    report = build_report(state, review.ledger.verify(SCOPE))
    assert [o["objective"] for o in report["objectives"]] == ["assignment", "liability"]
    review.close()


def test_mapping_is_incomplete_while_the_inventory_is() -> None:
    review = ly.configure("sqlite:///:memory:")
    with review.session(SCOPE, actor="a") as run:
        run.publish(portfolio(completeness="partial"), "S1")
        coverage = objective_coverage(review.ledger.state(SCOPE))["assignment"]
    assert not coverage.mapping_complete
    assert "inventory enumeration is not complete" in coverage.mapping
    review.close()


def test_new_facts_round_trip_through_the_codec() -> None:
    header: dict[str, Any] = {"scope": SCOPE, "snapshot": "S1", "seq": 3}
    for fact in (
        SelectionRecorded(event_id="E1", refs=("U001",), stage="rerank", **header),
        CaptureDegraded(event_id="E2", reason="disk full", missing=("call c-1",), **header),
        CaptureReconciled(event_id="E3", degraded="E2", outcome="lost", proof="log", **header),
        CallStarted(
            event_id="E4",
            call_id="c",
            operation="submit",
            target="f",
            model="m",
            parameters="p",
            **header,
        ),
        CallEnded(
            event_id="E5", call_id="c", status=CallStatus.OK, returned=3, truncated=True, **header
        ),
    ):
        assert decode_fact(encode_fact(fact)) == fact
