# Performance

Measurements, how they were taken, and what they led to (PER-01, PER-02, PER-03, T31). These are measurements on one development machine, not budgets. Budgets are set only after a reproducible baseline on the baseline machine is ratified, and no figure here should be read as achieved speed elsewhere.

## Method

`lacunary benchmark` (or `lacunary.bench.run`) runs every scenario with one cold repetition, reported apart, then at least five measured repetitions. Latencies are pooled across measured repetitions and reported as p50, p95 and p99 by nearest rank, with every raw sample kept in the output. The data generator is deterministic for a seed (`bench-gen/1`, seed 20261222): documents of 40 units, questions requiring one to three units of one document, heavy-tailed risk weights, and 100 questions that all depend on one document so that revising it reopens exactly 100 answers. The replay stream mixes retrievals, deliveries and answers in commands of 100 facts, and 10% of commands are retried under the same key.

Time is broken out by phase. Code marks phases with `lacunary.domain.phases.phase`; nested phases pause their parent, so nothing is counted twice, and nothing is measured unless a recorder is active.

| Phase | What it covers |
| --- | --- |
| host | The instrumented function itself. It stands in for model and network time, and is kept apart from everything Lacunary adds. |
| extraction | Selectors and receipt extractors |
| serialization | RFC 8785 encoding, record digests, command digests |
| waiting | Lock and `BEGIN IMMEDIATE` acquisition |
| projection | The engine applying facts |
| commit | Everything else inside the durable write, including the fsync |
| query | Summaries and gap lists |

Durability is never relaxed: stores run with `synchronous=FULL` and write-ahead logging, one transaction per command. Replay is measured in a fresh process, so its peak memory is its own. Setup (publishing the inventory) is outside the timed operations; local data transfer is in-process, so there is none to report separately. Only the local profile exists, so there are no shared-store results to keep apart.

`lacunary benchmark --baseline earlier.json` attributes a regression to the phase whose time per operation grew most. The tests inject a slow disk under the write and a CPU-heavy step in the engine, and check that each is attributed to commit and to projection respectively (T31). Every gate run saves a tiny-profile measurement in `.gate/<commit>/benchmark.json`.

## Machine

The specification's provisional baseline is four dedicated cores, 16 GiB of RAM and a local SSD. The figures below come from a development laptop instead: Apple M4 Pro, 12 cores (not dedicated), 24 GiB, internal SSD, macOS 26.2, CPython 3.11.13, SQLite 3.47.1, Lacunary 0.0.1. Raw results: `benchmarks/results/2026-12-22-small-apple-m4-pro.json`.

## Results: small profile

100,000 units, 10,000 questions, 100,000 facts for replay. The specification's targets are stated for the representative profile (ten times larger), so this is a first look, not a test against them.

| Operation | Target (representative) | p50 | p95 | p99 |
| --- | --- | --- | --- | --- |
| Observe a 20-reference return, added | p95 under 2 ms excluding the durable commit | 1.80 ms | 2.14 ms | 2.96 ms |
| of which outside commit and waiting | | 0.92 ms per call (mean) | | |
| Controlled call, 20 references, added (intent and outcome commits) | | 3.59 ms | 4.07 ms | 4.69 ms |
| Controlled commit of 100 observations | p95 under 50 ms including durability | 7.24 ms | 10.34 ms | 11.01 ms |
| Current summary and top 20 gaps, warm | p95 under 100 ms | 20.5 ms | 23.2 ms | 25.0 ms |
| Invalidate 100 dependent answers | p95 under 250 ms excluding manifest enumeration | 61.0 ms | 74.5 ms | 74.5 ms |
| Sustained commits of 10 facts | | 2.75 ms | 3.44 ms | 5.81 ms |
| Bursts of 50 single-fact commits | | 1.68 ms | 2.16 ms | 2.61 ms |

Sustained throughput was 3,533 facts per second with one writer committing ten facts at a time. Replaying 100,000 facts from nothing took 1.80 s (p50) with a peak of 347 MB; restoring from a checkpoint at the head took 1.68 s with a peak of 647 MB. The store held about 1,172 bytes per inventory unit after the replay stream was written.

Mean time per observed call by phase: extraction 0.004 ms, serialization 0.15 ms, waiting 0.01 ms, projection 0.76 ms, commit 0.85 ms. The observe-mode commit is synchronous in the calling thread, so there is no queue delay to report.

## What the first measurement found, and what changed

**Every commit rebuilt and stored the whole projection.** At this profile an observed call added about 90 ms, 85% of it summarizing and ranking all 10,000 questions and serializing the result inside the write. A commit now stores the projection position (head and snapshot), which is what the specification's stream row holds; the projection is derived on read. Added latency per observed call fell to 1.80 ms (p50). See decision 0024.

**Ranking built every gap to return twenty.** A limited ranking now selects the top entries by their sort key and builds only those, in the same order as the full ranking (a property test checks the prefix).

**Revising the inventory re-validated every unit with eagerly formatted messages.** Validation formatted three error messages per unit even when nothing failed, and encoding a manifest deep-copied every unit. Both now do the work only when needed. Invalidating 100 answers fell from 317 ms to 74.5 ms (p95), and encoding a 100,000-unit manifest from about 1.7 s to 0.09 s.

## Bottlenecks still open

- **A revision re-validates the whole effective inventory.** Most of the 61 ms to invalidate 100 answers is checking all 100,000 units and 10,000 questions, not the invalidation. Validating only the changed members of a delta would make it proportional to the change.
- **Checkpoints are large and restore is decode-bound.** A checkpoint re-encodes the full manifest and every answer as JSON; restoring holds the raw body, the parsed JSON and the rebuilt state at once, and re-serializes them to check the digest. That is why restore used more memory than a full replay and was barely faster. Referring to the manifest by its event rather than copying it, and checking the digest on the stored bytes, are the obvious next steps.
- **Summaries are proportional to the review.** A warm summary is about 20 ms at 10,000 questions because coverage and statuses are recomputed from sets on every read. Maintaining counters incrementally in the engine would make it independent of size.
- **Publishing a large inventory is dominated by RFC 8785 encoding**, which defines the integrity profile and is not something to trade away for speed.

## Not yet measured

The representative, stress and M&A profiles, the baseline machine, and multiple producers. `lacunary benchmark --profile representative` runs the representative profile; expect it to take a long time.
