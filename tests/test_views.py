"""Authorized subsets, as-of and run-only views, gap filters with signed cursors, and rankers
(SEC-02, MET-05, GAP-04, GAP-05, test T05's access clause)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest

import lacunary as ly
from lacunary.application import Action, Forbidden, OwnerAuthorizer
from lacunary.domain import ErrorCode, GapQuery, Rejected, Status
from lacunary.engine import WeightedRanker
from tests.test_sdk import S1, S2, SCOPE, counter_ids

OWNER = "owner"


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure(
        "sqlite:///:memory:",
        ids=counter_ids(),
        authorizer=OwnerAuthorizer(
            OWNER,
            grants={"auditor": frozenset({Action.READ}), "agent": frozenset(Action)},
            hidden={"agent": frozenset({"D3"})},
        ),
    )
    with handle.session(SCOPE, actor="lead", principal=OWNER) as run:
        run.publish(S1, "S1")
        run.record_delivery(["U1", "U2", "U3a"])
        run.record_assessment("K1", ["U1"])
    yield handle
    handle.close()


def test_unknown_principals_are_denied_by_default(review: ly.Review) -> None:
    with pytest.raises(Forbidden), review.session(SCOPE, actor="x", principal="stranger"):
        pass


def test_a_read_grant_does_not_allow_recording(review: ly.Review) -> None:
    with review.session(SCOPE, actor="auditor", principal="auditor") as run:
        assert run.coverage().questions.count.as_pair() == [1, 3]
        with pytest.raises(Forbidden):
            run.record_retrieval(["U1"])
        with pytest.raises(Forbidden):
            run.next_action()


def test_hidden_documents_restrict_every_derived_number(review: ly.Review) -> None:
    with review.session(SCOPE, actor="agent", principal="agent") as run:
        summary = run.coverage()
        assert set(summary.statuses) == {"K1", "K2"}  # K3 is about the hidden scan
        assert summary.questions.weight.as_pair() == [2, 8]
        assert [g.id for g in run.gaps().blocked] == []
        with pytest.raises(Rejected):
            run.explain("K3")
        report = run.report()
        assert report["labels"][0].startswith("authorized subset")
        assert "D3" not in run.report_markdown()


def test_permissions_are_rechecked_on_every_operation(review: ly.Review) -> None:
    with review.session(SCOPE, actor="auditor", principal="auditor") as run:
        run.coverage()
        review.authorizer = OwnerAuthorizer(OWNER)  # access revoked during the session
        with pytest.raises(Forbidden):
            run.coverage()


def test_as_of_views_are_labeled_historical(review: ly.Review) -> None:
    first = next(
        f.seq for f in review.ledger.facts(SCOPE) if type(f).__name__ == "ManifestPublished"
    )
    with review.session(SCOPE, actor="lead", principal=OWNER) as run:
        run.publish(S2, "S2")
        now, then = run.coverage(), run.coverage(as_of=first)
        report = run.report(as_of=first)
    assert now.snapshot == "S2" and then.snapshot == "S1"
    assert then.current == {}
    assert report["labels"][0] == f"historical view as of sequence {first}"


def test_run_only_coverage_separates_inherited_answers(review: ly.Review) -> None:
    with review.session(SCOPE, actor="second", principal=OWNER, run_id="run-2") as run:
        run.record_assessment("K2", ["U2", "U3a"])
        view = run.run_coverage()
    assert view.completed_questions == ("K2",)
    assert view.inherited == ("K1",)
    assert view.completed.weight.as_pair() == [6, 10]


def _with_more_questions() -> ly.Manifest:
    extra = [
        ly.Question(f"Q{i}", "F9", "obligation", ("U1",), (), weight=i, category="cat-a")
        for i in range(1, 6)
    ]
    return dataclasses.replace(S1, questions=(*S1.questions, *extra))


def test_filters_select_gaps_by_every_field(review: ly.Review) -> None:
    with review.session(SCOPE, actor="lead", principal=OWNER) as run:
        run.publish(_with_more_questions(), "S1b")
        page = run.gap_page(GapQuery(categories=("cat-a",), min_weight=3))
        assert [g.id for g in page.gaps] == ["Q5", "Q4", "Q3"]
        assert run.gap_page(GapQuery(objectives=("control-v1",))).gaps[0].id == "K2"
        assert run.gap_page(GapQuery(statuses=("blocked",))).total == 0
        assert [g.id for g in run.gap_page(GapQuery(statuses=("blocked",))).blocked] == ["K3"]
        assert run.gap_page(GapQuery(actor="lead")).total == 0  # nothing has reopened yet
        run.record_assessment("K2", ["U2", "U3a"])
        published = run.publish(S2, "S2")
        position = published.head - len(published.derived)  # the amendment's own position
        reopened = run.gap_page(GapQuery(reopened_since=position))
        assert [g.id for g in reopened.gaps] == ["K2"]
        assert run.gap_page(GapQuery(reopened_since=position + 1)).total == 0
        assert [g.id for g in run.gap_page(GapQuery(actor="lead")).gaps] == ["K2"]
        assert run.gap_page(GapQuery(actor="someone else")).total == 0


def test_cursors_page_a_stable_list_and_go_stale(review: ly.Review) -> None:
    with review.session(SCOPE, actor="lead", principal=OWNER) as run:
        run.publish(_with_more_questions(), "S1b")
        first = run.gap_page(limit=2)
        assert first.total == 6 and first.next_cursor is not None
        second = run.gap_page(cursor=first.next_cursor, limit=2)
        assert [g.id for g in first.gaps + second.gaps] == [
            g.id for g in run.gap_page(limit=4).gaps
        ]
        with pytest.raises(Rejected) as other_query:
            run.gap_page(GapQuery(min_weight=2), cursor=first.next_cursor, limit=2)
        assert other_query.value.code is ErrorCode.STALE_CURSOR
        forged = first.next_cursor[:-1] + ("0" if first.next_cursor[-1] != "0" else "1")
        with pytest.raises(Rejected) as invalid:
            run.gap_page(cursor=forged, limit=2)
        assert invalid.value.code is ErrorCode.INVALID_CURSOR
        run.record_retrieval(["U1"])  # the position moves
        with pytest.raises(Rejected) as stale:
            run.gap_page(cursor=first.next_cursor, limit=2)
        assert stale.value.code is ErrorCode.STALE_CURSOR
        with pytest.raises(Rejected):
            run.gap_page(limit=101)
        assert len(run.gap_page().gaps) == 6  # default page holds up to 20


def test_a_ranker_shows_its_contributions_and_leaves_weights_alone(review: ly.Review) -> None:
    ranker = WeightedRanker(risk=1.0, novelty=0.5)
    with review.session(SCOPE, actor="lead", principal=OWNER) as run:
        run.publish(_with_more_questions(), "S1b")
        page = run.gap_page(ranker=ranker)
    top = page.gaps[0]
    assert top.score is not None and top.score.ranker == "weighted/1"
    assert set(top.score.contributions) == {"risk", "cost", "novelty", "uncertainty"}
    assert top.score.tie_break == "gap ID, UTF-8 bytes"
    assert {g.id: g.weight for g in page.gaps}["K2"] == 6  # raw weight unchanged
    statuses = {g.id: g.status for g in page.gaps}
    novel = [g for g in page.gaps if statuses[g.id] is Status.UNTOUCHED]
    assert all(g.score and g.score.contributions["novelty"] == 0.5 for g in novel)
