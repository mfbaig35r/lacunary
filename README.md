# Lacunary

Review coverage for document-review agents. Lacunary records what a review pipeline retrieved, what reached the model in full and which questions have a current, evidenced answer. When a source is replaced it reopens exactly the answers that depended on it, and it ranks what is left into a next action.

It does not issue legal opinions, certify correctness or sign anything off.

## Status

See [`docs/STATUS.md`](docs/STATUS.md) for the requirement-by-requirement audit and what needs the owner.

Gate A (the executable local slice) and gate B (the embeddable SDK) are implemented; see the status page for the four gate B requirements that are partial and why.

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

Configuration can also come from a TOML file and `LACUNARY_<SECTION>__<KEY>` environment variables (`ly.configure(config="lacunary.toml")`); explicit arguments win, and host limits bound everything. Pydantic AI agents can use `lacunary.adapters.pydantic_ai.LacunaryCapability` (`pip install "lacunary[pydantic-ai]"`).

## Command line

```bash
lacunary doctor    --store sqlite:///review.db --scope tenant/matter/collection
lacunary validate  events.jsonl                      # or a .toml configuration
lacunary replay    --store sqlite:///review.db --scope tenant/matter/collection
lacunary report    --store sqlite:///review.db --scope tenant/matter/collection --markdown
lacunary benchmark --profile small --out results.json
```

Output is JSON (or Markdown for `report --markdown`); status 0 is success, 1 means what was checked failed, 2 is a usage error. Commands never create a store and write files only to an explicit `--out`.

## Layout

| Path | Contents |
| --- | --- |
| `src/lacunary/domain` | Frozen domain types. No I/O. |
| `src/lacunary/engine` | Deterministic transitions and read-only queries. No clocks, SQL or network. |
| `src/lacunary/stores` | SQLite and in-memory event stores, blob stores, migrations, integrity profiles. |
| `src/lacunary/application` | `Ledger`: idempotent commands, positions, atomic commit, as-of reads, verification. |
| `src/lacunary/sdk` | `configure`, the `retrieve` / `submit` / `analyze` decorators, sync and async sessions. |
| `src/lacunary/providers` | `LocalExport`: an immutable host export as manifest, chunk map and exact-version fetch. |
| `src/lacunary/adapters` | Format translation (fixture interchange, fact contract) and the Pydantic AI capability. |
| `src/lacunary/cli.py`, `src/lacunary/bench.py` | The `lacunary` command and the benchmark harness. |
| `contracts/`, `fixtures/` | The portable contract and worked case. Not used by the runtime. |
| `checks/verify.py` | The handoff's independent reference checker, kept unmodified as a test oracle. |
| `docs/spec/` | Specification, requirement and test CSVs, original handoff notes. |
| `docs/decisions/` | Decision records: what was chosen where the spec is silent or strict, and why. |
| `docs/*.md` | Building and compatibility, writing providers, data handling, evaluation method, performance. |
| `benchmarks/results/` | Raw benchmark measurements with their method and environment. |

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

The gate runs lint, formatting, strict typing, the import-layer contract, the tests on Python 3.11 and 3.15, the handoff's reference checker, an offline install of the built wheel running the example (`scripts/clean_install.sh`), and the release mutation checks (`scripts/mutation_checks.py`): the suite must fail if a duplicate earns extra credit, a stale result stays current or an unreadable document drops out of scope. Last, it saves a tiny-profile benchmark beside its logs.

See `docs/building.md` for wheels, compatibility and upgrades, `CHANGELOG.md` for what changed, and `SECURITY.md` to report a vulnerability.

## License

Apache License 2.0. See [`LICENSE`](LICENSE).
