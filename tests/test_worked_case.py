"""Section 09 worked case and the gate A cross-checks that go beyond the fixture's answer key."""

from __future__ import annotations

import copy

import pytest

from lacunary.adapters.interchange import project
from lacunary.domain import ErrorCode, Operation, Rejected, ReopenCode, Status
from lacunary.engine import apply_batch, explain, next_action, rank, summarize
from tests.support import EVENTS, decode, run, state_at


def test_fix01_amendment_reopens_only_the_dependent_answer() -> None:
    summary = summarize(state_at(7))
    assert summary.delivered.weight.as_pair() == [5, 10]
    assert summary.analyzed.weight.as_pair() == [2, 10]
    assert summary.current == {"K1": "A1"}
    assert summary.stale == ("K2",)
    assert summary.statuses == {"K1": Status.CURRENT, "K2": Status.STALE, "K3": Status.BLOCKED}


def test_fix01_prior_delivery_survives_the_new_snapshot() -> None:
    state = state_at(7)
    assert "U2" in state.delivered
    assert explain(state, "K2").delivered == ("U2",)


@pytest.mark.parametrize("seq", range(1, len(EVENTS) + 1))
def test_fix01_scan_stays_visibly_blocked(seq: int) -> None:
    ranked = rank(state_at(seq))
    assert [g.id for g in ranked.blocked] == ["K3"]
    assert ranked.blocked[0].operation is Operation.REPAIR_SOURCE


def test_fix01_direct_delivery_infers_no_retrieval() -> None:
    state = state_at(8)
    assert "U3b" in state.delivered
    assert "U3b" not in state.retrieved
    assert summarize(state).retrieved.count.as_pair() == [2, 3]


def test_t09_history_keeps_the_old_amendment() -> None:
    state = state_at(9)
    history = explain(state, "K2").history
    assert [a.assessment_id for a in history] == ["A2", "A3"]
    assert {c.unit for c in history[0].evidence} == {"U2", "U3a"}
    assert history[0].snapshot == "S1"
    current = explain(state, "K2").current
    assert current is not None and {c.unit for c in current.evidence} == {"U2", "U3b"}
    sixth = summarize(state_at(6))
    assert sixth.current == {"K1": "A1", "K2": "A2"}


def test_t09_report_mentions_the_scan_at_full_delivery() -> None:
    state = state_at(9)
    assert summarize(state).delivered.count.as_pair() == [3, 3]
    action = next_action(state)
    assert action.gap is None and action.stop_reason == "ONLY_BLOCKED_WORK"
    assert "D3 is unparsed" in action.blocked[0].reason


def test_t20_next_action_after_the_amendment() -> None:
    action = next_action(state_at(7))
    assert action.gap is not None
    gap = action.gap
    assert (gap.id, gap.status, gap.operation) == ("K2", Status.STALE, Operation.DELIVER_UNITS)
    assert gap.missing_units == ("U3b",)
    assert gap.reusable_units == ("U2",)
    assert gap.reopen is not None
    assert gap.reopen.codes == (ReopenCode.DEPENDENCY_CHANGED,)
    assert (gap.reopen.removed_units, gap.reopen.added_units) == (("U3a",), ("U3b",))
    assert "U3a replaced by U3b" in gap.reason
    assert "U2 remains valid evidence" in gap.reason
    assert [g.id for g in action.blocked] == ["K3"]


def test_t20_ties_break_by_gap_id_bytes() -> None:
    event = copy.deepcopy(EVENTS[0])
    questions = event["payload"]["questions"]
    for q in questions:
        q["weight"], q["requires"], q["blocked_by"] = 1, ["U1"], []
    questions.append({**questions[0], "id": "K10"})
    order = [g.id for g in rank(run([event])).actionable]
    assert order == ["K1", "K10", "K2", "K3"]


def test_assess_is_offered_once_evidence_is_complete() -> None:
    gap = next_action(state_at(5)).gap
    assert gap is not None
    assert (gap.id, gap.operation) == ("K2", Operation.ASSESS)
    assert gap.missing_units == ()


def test_x01_repeated_retrieval_counts_each_unit_once() -> None:
    again = copy.deepcopy(EVENTS[1])
    again["event_id"], again["seq"] = "E2b", 3
    state = run([*EVENTS[:2], again])
    assert summarize(state).retrieved.count.as_pair() == [3, 3]


def test_x02_two_partials_never_make_a_full_delivery() -> None:
    second = copy.deepcopy(EVENTS[2])
    second["event_id"], second["seq"] = "E3b", 4
    state = run([*EVENTS[:3], second])
    assert "U3a" not in state.delivered
    with pytest.raises(Rejected) as rejected:
        bad = copy.deepcopy(EVENTS[5])
        bad["seq"] = 5
        bad["payload"]["evidence"][1]["delivery"] = "E3b"
        apply_batch(state, [decode(bad)])
    assert rejected.value.code is ErrorCode.INVALID_EVIDENCE


def test_x03_delivery_credits_only_the_evidenced_question() -> None:
    summary = summarize(state_at(4))
    assert summary.delivered.count.as_pair() == [2, 3]
    assert summary.current == {"K1": "A1"}
    assert summary.statuses["K2"] is Status.PARTIAL


def test_x05_late_result_on_retired_snapshot_earns_no_credit() -> None:
    late = copy.deepcopy(EVENTS[5])
    late["seq"], late["event_id"] = 8, "E-late"
    state = state_at(7)
    with pytest.raises(Rejected) as rejected:
        apply_batch(state, [decode(late)])
    assert rejected.value.code is ErrorCode.STALE_SNAPSHOT
    assert summarize(state).current == {"K1": "A1"}


def test_reordered_requirements_do_not_reopen() -> None:
    republish = copy.deepcopy(EVENTS[0])
    republish["seq"], republish["event_id"], republish["snapshot"] = 7, "E7", "S1b"
    for q in republish["payload"]["questions"]:
        q["requires"].reverse()
    state = run([*EVENTS[:6], republish])
    assert summarize(state).current == {"K1": "A1", "K2": "A2"}


def test_weight_change_reranks_without_reopening() -> None:
    republish = copy.deepcopy(EVENTS[0])
    republish["seq"], republish["event_id"], republish["snapshot"] = 5, "E5", "S1b"
    republish["payload"]["questions"][0]["weight"] = 9
    state = run([*EVENTS[:4], republish])
    assert summarize(state).current == {"K1": "A1"}
    assert summarize(state).questions.weight.as_pair() == [9, 17]


def test_projection_is_a_pure_function_of_state() -> None:
    state = state_at(9)
    assert project(state) == project(state.copy())


def test_t30_a_unit_cited_by_two_answers_counts_once() -> None:
    publish = copy.deepcopy(EVENTS[0])
    publish["payload"]["questions"][1]["requires"] = ["U1", "U2"]  # K2 now also relies on U1
    deliver = copy.deepcopy(EVENTS[2])
    deliver["payload"].update(full=["U1", "U2"], partial=[])
    k1 = copy.deepcopy(EVENTS[3])
    k2 = copy.deepcopy(EVENTS[5])
    k2["seq"], k2["event_id"] = 5, "E5"
    k2["payload"]["evidence"] = [{"unit": "U1", "delivery": "E3"}, {"unit": "U2", "delivery": "E3"}]
    summary = summarize(run([publish, EVENTS[1], deliver, k1, k2]))
    assert summary.current == {"K1": "A1", "K2": "A2"}
    assert summary.analyzed.count.as_pair() == [2, 3]
    assert summary.analyzed.weight.as_pair() == [5, 10]
