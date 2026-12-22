# 0015. Engine policy, checkpoints and local store ownership

- Status: Accepted
- Effective: 0.0.1 (this change)
- Requirements: RUS-01, ARC-02, MET-03, SEC-01, DB-01

## Decision

`apply_batch(state, facts, policy)` takes a `Policy` value: a revision, the one boundary at which delivery counts and a bound on batch size. A stream is bound to the policy revision of its first write; a ledger with another revision is refused with `POLICY_MISMATCH` rather than replaying under different rules. Replays apply facts in chunks of the policy's bound.

`snapshot(state)` and `restore(checkpoint)` exchange a canonical JSON checkpoint (`lacunary-checkpoint/1`) bound to the engine and policy revision and protected by a digest of its body. Behavior-bearing order, such as which delivery is latest, is preserved; derived indexes are rebuilt from the manifest. The ledger saves checkpoints on request and, on a cold start, restores the latest one only if the ledger's record digest at its position still matches; otherwise it replays everything and says why in `Ledger.restored_from`.

An unspecified weight resolves to 1 with `weight_basis: "default"`; hosts may record what resolved any weight in the same field.

A local store records one owner when created and refuses another. It refuses a database file that other users can read or write unless `allow_shared=True`.

## Consequences

Checkpoints are written only when asked for (`Ledger.checkpoint`); there is no automatic cadence yet. The owner check defaults to the operating-system login name, which protects against mix-ups, not against a hostile local user.

## Tests

`tests/test_checkpoint.py::test_t19_cold_start_from_a_checkpoint_matches_full_replay`, `tests/test_checkpoint.py::test_untrustworthy_checkpoint_falls_back_to_replay`, `tests/test_checkpoint.py::test_a_stream_keeps_the_policy_it_was_written_with`, `tests/test_checkpoint.py::test_store_refuses_files_other_users_can_read`
