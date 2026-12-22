# Engine contract

The coverage engine is specified by its inputs and outputs, so a native engine can replace the Python one without changing behavior (RUS-01, RUS-02). The Python engine in `src/lacunary/engine` is the reference.

## Interface

```text
apply_batch(state, ordered_facts, policy, record=False)
                                          -> Applied(state, accepted, deduplicated, reopened,
                                                     derived)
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
- **Derived facts.** Applying a fact can derive `assessment.superseded` (an answer superseded, replaced by an agreeing one, put in conflict, or set aside by adjudication) and `dependency.changed` (one per reopened answer). Their event IDs are `d-` and the first 40 hex digits of SHA-256 over the cause's event ID, the kind (`superseded` or `reopened`) and the subject (the prior assessment or the question), separated by U+001F. With `record`, the batch may not contain derived facts (`DERIVED_FACT`) and the engine appends the ones it derived after the batch, in derivation order, at the next positions. Without it, a derived fact is accepted only if it equals what was derived (`DERIVED_MISMATCH`). Derived facts are exempt from the snapshot check and do not count as activity.
- **Impact bound.** If tracing reopenings from one fact would visit more than `policy.max_impact` answers, the answers already reached reopen and every answer still current is held (`held`, by question, with the cause and the assessment). Held questions have status `blocked`, the blocker `impact-review:<cause>` and the operation `review_impact`, and reject new answers with `BLOCKED`. `impact.reviewed` must name every question held for its cause exactly once (`INCOMPLETE_REVIEW`, or `NO_IMPACT_HOLD` if none is held): kept answers become current, the rest reopen with `IMPACT_BOUND`. A later snapshot that changes a held question reopens it for that change; one that drops it releases it.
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

Logical state is what `snapshot` serializes. Derived facts awaiting their record are not logical state: they are recorded in the same command as their cause, so none are outstanding at a checkpoint. Derived indexes (eligible membership, spanned units by document) are rebuilt from the active manifest on restore and must not be serialized as authoritative. A native engine may keep any private index, and must rebuild it from portable events when its checkpoint is incompatible.
