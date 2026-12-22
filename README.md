# Lacunary

Review coverage for document-review agents. Lacunary records what a review pipeline retrieved, what reached the model in full and which questions have a current, evidenced answer. When a source is replaced it reopens exactly the answers that depended on it, and it ranks what is left into a next action.

It does not issue legal opinions, certify correctness or sign anything off.

## Status

See [`docs/STATUS.md`](docs/STATUS.md) for the requirement-by-requirement audit and what needs the owner.

Gate A, every requirement implemented (see `docs/spec/Lacunary_Technical_Requirements_v1.md`, section 33):

- [x] 01 Typed domain objects and the synthetic example
- [x] 02 Pure Python transitions, exact counters, ranked gaps
- [x] 03 SQLite event store, atomic receipts, replay
- [x] 04 Direct API, decorators, local report
- [x] 05 Amendment case and baseline evaluation from a clean wheel, offline
- [x] Document accounting: inventory completeness, partial parses, exclusions, expected-but-missing documents, applicability
- [x] Spans and versions: byte offsets, per-request span coverage, local export provider with chunk mapping
- [x] Dependencies: typed evidence edges, reverse indexes, conservative family invalidation
- [x] Fact catalog: selection, capture degradation and reconciliation, per-objective coverage, assessment and call fields
- [x] fact/1 JSON Schema, engine policy and checkpoints, default weights, store ownership, report basis, planning loop record, saved counterexamples

## Use

```python
import lacunary as ly

review = ly.configure(store="sqlite:///review.db")


@review.retrieve(refs=lambda rows: [row.source_ref for row in rows])
async def search(query):
    return await existing_index.search(query)


@review.submit(receipt=lambda call: ly.Handoff(full=units_sent_in_full(call.args[0])))
async def ask(request):
    return await existing_client.send(request)


@review.analyze(result=lambda answer: ly.Assessment(answer.question, answer.cited_units))
async def assess(question, request):
    return parse_result(question, await ask(request))


async with review.session(scope=ly.Scope("tenant", "matter", "collection"), actor="me") as run:
    await run.publish(manifest, snapshot="S1")
    rows = await search(question.text)
    await assess(question, pack(rows))
    print(await run.report_markdown())
```

The host keeps its index, model client, chunking and storage. Extractors say which canonical units a call returned, which ones reached the model in full, and which units an answer relied on. Decorated functions can run before any inventory exists: their activity is counted and kept out of coverage until a manifest is published.

In the default `observe` mode a capture problem never changes host behavior: it is counted in `review.health` and passed to an optional `on_health` callback. In `controlled` mode a call outside a session fails before it runs, and a call that cannot be recorded raises `CaptureError`.

## Layout

| Path | Contents |
| --- | --- |
| `src/lacunary/domain` | Frozen domain types. No I/O. |
| `src/lacunary/engine` | Deterministic transitions and read-only queries. No clocks, SQL or network. |
| `src/lacunary/stores` | SQLite event store: ordered facts, digest chain, receipts, projection. |
| `src/lacunary/application` | `Ledger`: idempotent commands, positions, atomic commit, as-of reads, verification. |
| `src/lacunary/sdk` | `configure`, the `retrieve` / `submit` / `analyze` decorators, sync and async sessions. |
| `src/lacunary/providers` | `LocalExport`: an immutable host export as manifest, chunk map and exact-version fetch. |
| `src/lacunary/adapters` | Format translation, starting with the fixture interchange format. |
| `contracts/`, `fixtures/` | The portable contract and worked case. Not used by the runtime. |
| `checks/verify.py` | The handoff's independent reference checker, kept unmodified as a test oracle. |
| `docs/spec/` | Specification, requirement and test CSVs, original handoff notes. |
| `docs/decisions/` | Decision records: what was chosen where the spec is silent or strict, and why. |

## Try it

```bash
uv run python examples/amendment_review.py
```

The worked amendment case from the specification, run through a toy host in controlled mode. It prints the report after the amendment and at the end, and checks the result against `fixtures/expected.json`.

## Baseline evaluation

```bash
uv run python -m evaluation.run_baseline
```

Scores two scripted reviewers on a synthetic portfolio with planted issues (`evaluation/corpus/portfolio-v1`): an ordinary retrieval-augmented pass and one that follows Lacunary's next action. Both use the same keyword "model", so the difference comes only from what reached it. The answer key is a separate file that reviewers never receive. Every miss is traced to a cause in the ledger: blocked, wrongly excluded, stale, unobserved, partial, or delivered but missed. The set is tiny and constructed to exercise each case; its figures describe the set, not any live matter.

## Develop

```bash
uv sync
uv run pytest
scripts/gate.sh          # the full local gate on a clean worktree of HEAD
```

The gate runs lint, formatting, strict typing, the import-layer contract, the tests on Python 3.11 and 3.15, the handoff's reference checker, an offline install of the built wheel running the example (`scripts/clean_install.sh`), and the release mutation checks (`scripts/mutation_checks.py`): the suite must fail if a duplicate earns extra credit, a stale result stays current or an unreadable document drops out of scope.
