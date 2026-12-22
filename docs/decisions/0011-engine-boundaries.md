# 0011. Engine extensions beyond the reference checker

- Status: Accepted
- Effective: 0.0.1 (1f33b0e onward)
- Requirements: EVD-01, OBS-01, RUS-01

## Decision

The engine rejects three things the reference checker does not test: a reused assessment ID (`DUPLICATE_ASSESSMENT`), a delivery at any boundary other than `model` (`UNSUPPORTED_BOUNDARY`, until per-boundary coverage exists) and call markers that do not pair up (`DUPLICATE_CALL`, `UNKNOWN_CALL`). Every batch is applied to a copy of the state so a rejection leaves the caller's state untouched; the copy costs time proportional to the state and is to be measured before any optimization.

## Tests

`tests/test_fixture.py::test_rejected_batch_leaves_state_untouched`, `tests/test_controlled.py::test_engine_checks_call_identity_and_allows_late_ends`
