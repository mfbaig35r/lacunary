# Status

Read this first. Updated 2026-12-22, at the end of gate B.

## Where things stand

Gate A (the executable local slice) and gate B (the embeddable SDK) are implemented. Of gate B's 42 requirements, 38 are done and 4 are partial, with the reasons below; gate A stands at 47 done and 2 partial. The local gate (`scripts/gate.sh`) passes on every commit: lint, formatting, strict typing, import layers, 429 tests on Python 3.11 and 3.15, the handoff's reference checker, an offline install of the wheel running the worked example, baseline evaluation and `lacunary doctor`, the three release mutation checks, and a tiny-profile benchmark saved with the gate logs.

The first measured baseline is in `docs/performance.md`. It found that every commit rebuilt the whole ranked projection; that is fixed, and the remaining bottlenecks are listed there.

Nothing has been pushed anywhere. There is no remote.

## Needs the owner

- **A license.** None is chosen. BLD-02 requires one before public distribution.
- **Publishing.** The name `lacunary` was unregistered on PyPI on 2026-12-22. Register it before anyone else does, if you intend to publish.
- **A security contact.** `SECURITY.md` points to the repository owner until a dedicated address exists.
- **Provisional decisions** (`docs/decisions/`): 0001 exact citation sets, 0002 evidence from earlier deliveries, 0008 status meanings, 0009 evaluation matching, 0010 manifest completeness default, 0013 dependency invalidation, 0014 degradation markers and trusted identity, 0017 to 0025 (all of gate B). The ones most worth your eye: 0018 (hitting the impact bound reopens everything instead of blocking), 0021 (observe mode now writes about three facts per call), 0023 (false positive rate kept as the spec defines it, abstentions beside it) 0024 (commits store the projection position, not the projection) and 0025 (supersession and dependency changes are derived facts that take stream positions).
- **The spec's own advice**, which I agree with: stop after gate B and instrument one real host before committing to the shared service (gate C).

## Gate B by requirement

| ID | Status | Where | Limits |
| --- | --- | --- | --- |
| PUR-03 | Done | decorators and direct calls produce the same facts (T11); `tests/test_sdk.py` | The service deployment is gate C. |
| REL-02 | Done | pure-Python wheel; SQLite; extras `contracts` and `pydantic-ai`; `tests/test_config.py` import test | |
| ARC-03 | Done | unverified client claims kept, never credited (0018) | |
| MOD-04 | Done | call, logical call, attempt, parent and root on call markers; runs are filters; `tests/test_sdk_depth.py` | |
| INV-04 | Done | `application/staging.py`; refresh failures keep the snapshot with a warning | |
| INV-05 | Done | source checks freeze activation; transitions show weight totals | |
| OBS-04 | Done | cache provenance; answer-cache hits deliver nothing | |
| EVD-03 | Done | absence certificates over a complete, examined universe | |
| EVD-04 | Done | supersession, conflicts, adjudication with rationale | Waivers are not modelled. |
| MET-05 | Done | as-of, run-only and authorized-subset views, labeled | |
| DEP-03 | Done | cycles impossible by construction; impact bound (0018) | At the bound, every answer reopens rather than being blocked for review. |
| SDK-03 | Done | `Session` and `AsyncSession` with the same surface; no hidden loop; pending writes reported at exit | |
| DEC-01 | Done | context variables per review; signed, expiring context tokens (`Session.token`, `Review.attach`) | |
| DEC-03 | Done | `ly.attr`, `ly.key`, callables; `max_items` bound; duplicate instrumentation wraps once | |
| DEC-04 | Done | `adapters/pydantic_ai.py`; delivery checked against the request as sent; claims when the provider may rewrite | Delivery needs the host to supply candidate unit texts. |
| EXT-02 | Done | `Review.capabilities` | |
| EXT-03 | Done | ports and `lacunary.conformance`; `docs/providers.md` | The spec's SnapshotStore is the event store's checkpoints plus `BlobStore`. |
| EXT-04 | Partial | trusted names only; local configuration only; worker-thread timeouts; version and outcome logged | Memory is not bounded and plugins are not isolated in a separate process. |
| CFG-01 | Partial | typed `lacunary` package, Python 3.11+, standard SQLite driver | No remote client yet, so no Pydantic API boundary; package not published. |
| CFG-02 | Done | `sdk/config.py` (0022) | |
| CFG-03 | Partial | extras for what exists; no I/O on import; no Rust toolchain | PostgreSQL, service transport, MCP and outlier-detection groups arrive with those features. |
| CFG-04 | Done | config digest per run; secrets provider; CLI | |
| EVT-04 | Done | per-family versions, adapters, stop at unknown | |
| CAT-03 | Done | export packages with SHA-256 blobs (T16) | |
| DB-02 | Done | SQLite indexes by scope and sequence; engine indexes for current answers, reverse dependencies and latest delivery; deltas | Status and gap order are engine indexes, not database indexes. |
| TXN-03 | Done | call and run markers; host marker file; capture health unknown until reconciled | |
| RPL-02 | Done | `lacunary-jcs/1` | |
| Catalog row B | Done | `assessment.superseded` and `dependency.changed` as ledger-derived facts (0025); `tests/test_derived.py` | Not a numbered requirement: the fact catalog's gate B row. |
| RPL-03 | Done | append-only triggers; reports state the local limit | Signed head anchoring is for shared deployments (gate C). |
| GAP-04 | Done | gap pages and signed cursors | |
| GAP-05 | Done | `WeightedRanker` with explained scores | |
| UI-01 | Done | `application/report.py` JSON and Markdown (0023) | Spend is not in the ledger; reports give call counts. |
| SEC-02 | Done | deny-by-default `OwnerAuthorizer`; rechecked on every operation; authorized-subset recomputation | |
| GOV-02 | Done | `docs/data-handling.md`; owner-only files | No encryption at rest: the host's job, documented. |
| OPS-01 | Done | `Review.health_report` | |
| OPS-02 | Done | `TelemetrySink`, `ConsoleTelemetry`, optional OpenTelemetry trace IDs | |
| VAL-03 | Done | abstentions, cleared controls, `needs_rerun`, labeled attachments; `docs/evaluation.md` | |
| PER-01 | Done | `domain/phases.py`, `lacunary.bench` | |
| PER-02 | Partial | method, seeds, repetitions, percentiles, peak memory, bytes per unit, sustained and bursts; `docs/performance.md` | Measured on a development laptop, not the baseline machine, and only the small profile. |
| PER-03 | Done | first baseline, bottlenecks fixed and listed; no budgets claimed | |
| RUS-02 | Done | `docs/engine-contract.md` | |
| BLD-02 | Done | `docs/building.md`, `docs/providers.md`, `docs/evaluation.md`, `docs/data-handling.md`, `SECURITY.md`, `CHANGELOG.md`, typed example | License and package ownership need the owner (above). |
| BLD-03 | Done | `lacunary.versions()`; store migrations; earlier stored projections still verify | No earlier release exists to test an upgrade from. |

## Gate A by requirement

| ID | Topic | Status | Where | Limits |
| --- | --- | --- | --- | --- |
| PUR-01 | What Lacunary must answer | Done | lacunary package; offline SQLite; `scripts/clean_install.sh` |  |
| PUR-02 | What Lacunary must answer | Partial | `:unbound` marker; `tests/test_sdk.py` T01 | Unbound activity never enters coverage. Binding it later to exact versions through an audited mapping is not built (decision 0006). |
| PUR-04 | What Lacunary must answer | Done | report notice; no sign-off stop reasons (0008) |  |
| REL-01 | Release scope and priorities | Done | `examples/amendment_review.py` |  |
| ARC-01 | Architecture and boundaries | Done | `application/ledger.py` |  |
| ARC-02 | Architecture and boundaries | Done | `engine/` (no clock, SQL, network); `Policy`; ids and time from callers |  |
| MOD-01 | Identity and data model | Done | scope in every key; `REUSED_UNIT` on full identity |  |
| MOD-02 | Identity and data model | Done | unit byte offsets, document length and digest; `tests/test_spans.py` | Hosts without spans fall back to trusted unit acknowledgments (0012). |
| MOD-03 | Identity and data model | Done | stable question keys; typed edges; `tests/test_dependencies.py` |  |
| INV-01 | Inventory and review scope | Done | manifest: watermark, versions, parse states, families, units, applicability, weights, exclusions, rules; digests from `LocalExport` | Chunk maps stay with the host export, not in the manifest. |
| INV-02 | Inventory and review scope | Done | `Completeness`; percentages withheld unless complete; `tests/test_inventory.py` | Named bounded subsets with their own denominators are not offered yet. |
| INV-03 | Inventory and review scope | Done | applicability applicable/inapplicable/unknown with reasons | Nothing stops an agent from publishing a manifest that rules its own question inapplicable: that needs authorization (gate C). |
| OBS-01 | What instrumentation can prove | Partial | delivery facts with spans, partial and truncation; call markers | Only the model boundary counts (policy); host-boundary delivery is gate B per-boundary coverage. |
| OBS-02 | What instrumentation can prove | Done | per-request span merge; `tests/test_spans.py` X02 |  |
| OBS-03 | What instrumentation can prove | Done | credit only for acknowledged full units; failed calls end without credit |  |
| EVD-01 | When an answer counts | Done | assessment fact: actor and role from session, evidence policy, conclusion ref, model, prompt; rejected attempts kept | Objective revision is the objective ID itself (for example `control-v1`). |
| EVD-02 | When an answer counts | Done | `adverse` flag; analyzed while remediation open |  |
| MET-01 | Coverage and reporting math | Done | `Coverage`, `Ratio`; exact pairs |  |
| MET-02 | Coverage and reporting math | Done | retrieved, selected, delivered, analyzed; `objective_coverage` | Objective mapping is the units its questions require (0014 notes). |
| MET-03 | Coverage and reporting math | Done | integer weights, `weight_basis`, default marker, half-up rendering, overflow guard |  |
| MET-04 | Coverage and reporting math | Done | report `basis`, inventory, capture, integrity, gaps | Actor filters arrived in gate B (UI-01). |
| FIX-01 | Worked case and expected results | Done | `tests/test_fixture.py`, `tests/test_worked_case.py` |  |
| DEP-01 | Dependency tracking and invalidation | Done | typed edges, reverse index, reason paths; `engine/dependencies.py` | Policy versions are not yet dependency edges. |
| DEP-02 | Dependency tracking and invalidation | Done | families and reviewed rules; conservative reassessment; T10 | Families are opt-in (0013). |
| SDK-01 | Python developer experience | Done | `configure`, sessions, decorators, direct API produce identical facts |  |
| SDK-02 | Python developer experience | Done | `Call`, `Handoff` (refs, spans, chunks), `Assessment` |  |
| DEC-02 | Decorator and adapter behavior | Done | observe and controlled modes; intents; degradation markers; reconciliation (0007, 0014) |  |
| EXT-01 | Providers and extensions | Done | `providers/local.py` `LocalExport` |  |
| EVT-01 | Event contract and ordering | Done | gap-free sequence under BEGIN IMMEDIATE |  |
| EVT-02 | Event contract and ordering | Done | `contracts/fact.schema.json`; `adapters/contract.py`; strict JSON loader (0016) |  |
| EVT-03 | Event contract and ordering | Done | idempotency keys and stored receipts |  |
| CAT-01 | Fact catalog and projection format | Done | call, retrieval, selection, delivery, assessment, capture facts | Retries as attempts of one logical call arrived in gate B (MOD-04). |
| CAT-02 | Fact catalog and projection format | Done | `adapters/interchange.py`; projection/1 fixtures |  |
| DB-01 | Storage model and indexes | Done | SQLite, migrations, FK, WAL, busy timeout, compaction; `tests/test_storage.py` |  |
| TXN-01 | Transactions, retries and failure | Done | `Ledger.submit`; crash tests T18 | Authorization is the local trusted-owner profile (SEC-01). |
| TXN-02 | Transactions, retries and failure | Done | controlled intent protocol; no redispatch |  |
| RPL-01 | Replay and integrity | Done | replay and as-of reads from the ledger alone; `UNAVAILABLE_POSITION` |  |
| GAP-01 | How gaps become actions | Done | gaps from eligible questions and blockers; blocked queue |  |
| GAP-02 | How gaps become actions | Done | gap ID, snapshot, sequence, versions, reasons, weight, missing evidence, blockers, urgency, estimated work, operation |  |
| GAP-03 | How gaps become actions | Done | operation choice; deliver exact units, assess, repair, obtain, resolve applicability |  |
| PLN-01 | Adaptive exploration and budgets | Done | `next_action`; `Session.plan()`; `plan.recorded` |  |
| SEC-01 | Authorization and isolation | Done | store owner; owner-only file mode | Protects against mix-ups, not a hostile local user (0015). |
| GOV-01 | Confidentiality and retention | Done | offsets and digests only; opaque conclusions; rejection reasons without values |  |
| VAL-01 | Evaluation and release evidence | Done | `evaluation/corpus/portfolio-v1` | One small, self-constructed corpus (0009). |
| VAL-02 | Evaluation and release evidence | Done | `lacunary.evaluation`; miss causes | Ambiguous findings are listed, not adjudicated. |
| TST-01 | Verification matrix | Done | gate; mutation release checks; saved counterexamples in `tests/regressions/` | Hypothesis shrinks the generated streams only partly. |
| RUS-01 | Boundary for a future Rust engine | Done | `apply_batch(state, facts, policy)`; `snapshot`/`restore` |  |
| BLD-01 | Implementation sequence | Done | domain, engine, application, stores, sdk, adapters (+ providers, evaluation, contracts); import-linter |  |
| DECIS-01 | Decisions before deployment | Done | `docs/decisions/` (25 records) |  |

## Next

The open performance bottlenecks (`docs/performance.md`): incremental validation of inventory deltas, a smaller checkpoint format, and incrementally maintained counters. Then gate C, after one real host has run on gate B.
