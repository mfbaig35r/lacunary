# 0003. Question definitions compare as sets

- Status: Accepted
- Effective: 0.0.1 (1f33b0e)
- Requirements: MOD-03, DEP-01

## Context

The reference checker compares a question's required units and blockers as ordered lists, so reordering them in a new snapshot reopens a current answer.

## Decision

The engine compares `requires`, `blocked_by` and, since b133a8e, applicability as sets and values. Weight alone never reopens an answer.

## Rationale

Order carries no meaning for evidence. Reopening on a reorder would discard valid work.

## Consequences

The engine and the reference checker diverge on manifests that only reorder these lists. The differential property tests keep lists sorted for that reason.

## Tests

`tests/test_worked_case.py::test_reordered_requirements_do_not_reopen`, `tests/test_worked_case.py::test_weight_change_reranks_without_reopening`
