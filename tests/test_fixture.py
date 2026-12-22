"""The companion fixture: every prefix, exact retries, invalid mutations and batch boundaries."""

from __future__ import annotations

import copy
import itertools
from typing import Any

import pytest

from lacunary.adapters.interchange import project
from lacunary.domain import ErrorCode, Rejected
from lacunary.engine import ReviewState, apply_batch
from tests.support import EVENTS, EXPECTED, INVALID, decode, oracle, replay, run


@pytest.mark.parametrize("end", range(1, len(EVENTS) + 1))
def test_every_prefix_matches_expected(end: int) -> None:
    assert replay(EVENTS[:end]) == EXPECTED[:end]


@pytest.mark.parametrize("end", range(1, len(EVENTS) + 1))
def test_exact_retry_changes_nothing(end: int) -> None:
    prefix = EVENTS[:end]
    assert replay([*prefix, prefix[-1]]) == EXPECTED[:end]


@pytest.mark.parametrize("case", INVALID, ids=[c["name"] for c in INVALID])
def test_invalid_case_is_rejected_with_its_code(case: dict[str, Any]) -> None:
    prefix = EVENTS[: case["prefix"]]
    with pytest.raises(Rejected) as rejected:
        replay([*prefix, case["mutated_event"]])
    assert rejected.value.code == case["error"]


def test_reference_checker_agrees() -> None:
    assert oracle().replay(EVENTS) == replay(EVENTS)


def _compositions(n: int) -> list[list[int]]:
    """Every way to cut n events into consecutive nonempty batches."""
    result = []
    for cuts in itertools.product([False, True], repeat=n - 1):
        sizes, size = [], 1
        for cut in cuts:
            if cut:
                sizes.append(size)
                size = 1
            else:
                size += 1
        result.append([*sizes, size])
    return result


def test_every_batch_boundary_reaches_the_same_state() -> None:
    expected = run(EVENTS)
    for sizes in _compositions(len(EVENTS)):
        assert run(EVENTS, sizes) == expected, sizes
    assert project(expected) == EXPECTED[-1]


def test_rejected_batch_leaves_state_untouched() -> None:
    state = run(EVENTS[:5])
    before = state.copy()
    stale = copy.deepcopy(EVENTS[5])
    stale["payload"]["evidence"][1]["delivery"] = "E3"  # U3a was only partial in E3
    with pytest.raises(Rejected) as rejected:
        apply_batch(state, [decode(EVENTS[5]), decode(EVENTS[6]), decode(stale)])
    assert rejected.value.code is ErrorCode.EVENT_ID_CONFLICT
    assert state == before


def _rescoped(tenant: str) -> list[dict[str, Any]]:
    events = copy.deepcopy(EVENTS)
    for event in events:
        event["scope"]["tenant"] = tenant
    return events


def test_second_scope_with_identical_ids_is_independent() -> None:
    first, second = run(EVENTS), run(_rescoped("other"))
    assert project(first) == project(second)
    assert first.scope != second.scope
    with pytest.raises(Rejected) as rejected:
        apply_batch(run(EVENTS[:3]), [decode(_rescoped("other")[3])])
    assert rejected.value.code is ErrorCode.WRONG_SCOPE


def test_empty_state_projects_without_a_snapshot() -> None:
    assert project(ReviewState())["snapshot"] is None
