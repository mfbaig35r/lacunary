# 0024. Measurement, and storing the projection position instead of the projection

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: PER-01, PER-02, PER-03, TXN-01, RPL-01

## Decision

Code marks phases (host, extraction, serialization, waiting, projection, commit, query) with `lacunary.domain.phases.phase`. Nothing is measured unless a recorder is active, and time is exclusive, so nested phases never double count. `lacunary.bench` and `lacunary benchmark` run the scenarios behind the specification's engineering targets on a seeded generator, with one cold and at least five measured repetitions, p50, p95 and p99 with raw samples, peak memory of a fresh replay process, bytes per unit, a sustained run and bursts. `compare` attributes a regression to the phase whose time per operation grew most (T31).

The first measurement showed that every commit rebuilt the full summary and ranking and stored it: at 100,000 units and 10,000 questions, an observed call cost about 90 ms, 85% of it in that projection. A commit now stores the projection position (head sequence and snapshot) in the same transaction, which is what the specification's stream row holds. The projection itself is the engine state, kept in memory and in checkpoints and derived on read. Verification now replays from nothing and compares the latest checkpoint's state with the replay at its position, and the stored position with the replay at the head, so a wrong but well-formed checkpoint is caught. Ranking with a limit builds only the gaps it returns, in the same order as a full ranking. Manifest encoding reads flat units and documents without a recursive copy.

Durability is unchanged: `synchronous=FULL`, one transaction per command.

## Consequences

Reading the full projection costs a summary and a ranking at read time rather than at every write. The numbers in `docs/performance.md` come from one development machine, not the provisional baseline machine, and are not budgets.

## Tests

`tests/test_performance.py::test_t31_slow_storage_is_attributed_to_commit`, `tests/test_performance.py::test_t31_a_heavy_projection_is_attributed_to_projection`, `tests/test_performance.py::test_a_limited_ranking_is_a_prefix_of_the_full_one`, `tests/test_performance.py::test_a_wrong_but_well_formed_checkpoint_fails_verification`
