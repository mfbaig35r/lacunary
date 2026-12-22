# Engine contract

The coverage engine is specified by its inputs and outputs, so a native engine can replace the Python one without changing behavior (RUS-01, RUS-02). The Python engine in `src/lacunary/engine` is the reference.

## Interface

```text
apply_batch(state, ordered_facts, policy) -> Applied(state, accepted, deduplicated, reopened)
summarize(state)                          -> Summary (exact pairs, statuses, inventory, capture)
rank(state)                               -> Ranked (actionable and blocked gaps, with reasons)
explain(state, question)                  -> Explanation (status, evidence, history, reopen path)
snapshot(state, policy)                   -> checkpoint bytes (lacunary-checkpoint/1)
restore(checkpoint, policy)               -> state
```

The engine has no clock, no randomness, no I/O, no database connection and no callbacks into the host. Time, IDs and positions arrive in the facts. The host owns durable commit and authorization.

## Determinism

- **Order.** Facts apply in sequence order; each must be the head plus one. A batch is atomic: any rejection leaves the input state unchanged (apply to a copy, discard on failure).
- **Duplicates.** A fact whose event ID was accepted before is skipped if identical and rejected with `EVENT_ID_CONFLICT` if not. Retries never add credit: coverage is computed over sets.
- **Ranking.** Descending risk weight, then descending count of required units without full delivery, then gap ID by UTF-8 bytes. Blocked gaps form a separate queue in the same order.
- **Order-bearing state.** Delivery order decides which delivery is the latest for a unit; checkpoints must preserve it.
- **Text.** Identifiers are opaque strings compared exactly. Offsets are UTF-8 byte offsets, half-open, on character boundaries. Canonical bytes follow the stream's integrity profile (RFC 8785 for `lacunary-jcs/1`).

## Bounds

- Integers are within the JSON safe range (2^53 - 1); ratios reject larger denominators.
- Weights are integers from 0 to 1,000,000.
- A batch holds at most `policy.max_batch` facts; replay chunks to that size.

## Revisions

- A stream is bound to one policy revision; a different revision is refused (`POLICY_MISMATCH`).
- Checkpoints carry format, engine and policy revisions and a body digest; any mismatch means replay from events instead.
- Event families are versioned major.minor; an unknown version stops replay at the last understood position (`UNSUPPORTED_EVENT`), and nothing after it is applied.

## Error categories

Every `ErrorCode` belongs to one `ErrorCategory`: `input` (malformed), `stream` (ordering, identity, idempotency, policy, batch bounds), `reference` (unknown, retired, excluded or reused names), `evidence` (evidence does not qualify) or `state` (valid, but not against the current snapshot or position). A native engine must return the same code for the same input; messages may differ.

## Logical state and local indexes

Logical state is what `snapshot` serializes. Derived indexes (eligible membership, spanned units by document) are rebuilt from the active manifest on restore and must not be serialized as authoritative. A native engine may keep any private index, and must rebuild it from portable events when its checkpoint is incompatible.
