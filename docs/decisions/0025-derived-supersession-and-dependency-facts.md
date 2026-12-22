# 0025. Supersession and dependency changes as derived facts

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: fact catalog row B (`assessment.superseded`, `dependency.changed`), EVD-04, DEP-01, RPL-01

## Decision

The two gate B fact families record consequences rather than observations, so the engine derives them and the ledger writes them; no client submits them. `assessment.superseded` says an answer stopped being current, with the answer that replaced it (or joined it in conflict), the outcome (superseded, replaced by an agreeing answer, conflict, adjudicated) and the explanation chain. `dependency.changed` says an answer lost credit, with the codes, the chain from the change to the question, the snapshots and the units removed and added. Each names the event ID of its cause.

They are appended after the command's own facts, in the same transaction, and listed in the receipt's `derived`. Their IDs are a digest of cause, kind and subject, so a replay derives the same ones. On replay the engine accepts a derived fact only if it is exactly what it derived; a forged one stops replay, and verification reports it rather than failing.

They sit in the stream, as the specification's catalog places them, so they take positions. A host that pins expected positions must read the head from each receipt. The portable interchange format (CAT-02) leaves them out: `export_events` omits derived facts and numbers the rest in order, so a ledger that carried the worked case exports exactly the worked case.

## Alternatives considered

A separate table outside the sequence would have kept positions as the fixture states them, but would split the fact catalog in two and give these facts weaker integrity than every other fact. Deriving them on read only would leave nothing to audit or subscribe to.

## Consequences

Streams written before this change have no derived facts and still replay and verify; their consequences are simply not recorded. One revision that reopens everything (the impact bound) writes one `dependency.changed` per answer. Health counts only the host's observations, not derived facts.

## Tests

`tests/test_derived.py`, and every fixture test through the ledger (`tests/support.py::carried`).
