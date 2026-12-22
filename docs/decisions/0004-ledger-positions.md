# 0004. The ledger assigns positions; a repeated event keeps its first one

- Status: Accepted
- Effective: 0.0.1 (b76a3be)
- Requirements: EVT-01, EVT-03, TXN-01

## Decision

A fact submitted with `seq` 0 is placed at the head of its scope's stream. A nonzero `seq` is an expected position, checked and never reassigned. A fact whose event ID was already accepted takes that original position, so an identical resubmission under a new idempotency key deduplicates and a changed one fails with `EVENT_ID_CONFLICT`. Reusing an idempotency key with different content fails with `IDEMPOTENCY_CONFLICT`.

## Consequences

One fact type serves both producers that know positions (imports, fixtures) and producers that do not (the SDK).

## Tests

`tests/test_ledger.py::test_same_event_under_a_new_key_is_deduplicated`, `tests/test_ledger.py::test_reused_key_with_different_content_conflicts`
