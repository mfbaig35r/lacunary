# Status

Read this first. Updated 2026-12-22 at commit `f45ea1d`.

## Where things stand

Gate A (the executable local slice) is implemented: 47 of its 49 requirements are done and 2 are partial by design, listed below. The local gate (`scripts/gate.sh`) passes on every commit: lint, formatting, strict typing, import layers, 290 tests on Python 3.11 and 3.15, the handoff's reference checker, an offline install of the wheel running the worked example and baseline evaluation, and the three release mutation checks.

Nothing has been pushed anywhere. There is no remote. No license is chosen.

## Needs the owner

Provisional decisions awaiting review (`docs/decisions/`): 0001 exact citation sets, 0002 evidence from earlier deliveries, 0008 status meanings, 0009 evaluation matching, 0010 manifest completeness default, 0013 dependency invalidation, 0014 degradation markers and trusted identity.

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
| MET-04 | Coverage and reporting math | Done | report `basis`, inventory, capture, integrity, gaps | Actor filters are not implemented; reports state `all actors`. |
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
| CAT-01 | Fact catalog and projection format | Done | call, retrieval, selection, delivery, assessment, capture facts | Attempt numbers are recorded but retries are not yet modelled as separate attempts of one logical call. |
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
| DECIS-01 | Decisions before deployment | Done | `docs/decisions/` (16 records) |  |

## Next

Gate B (embeddable SDK release), in the spec's order: provider contracts and ports, streaming iterators and retries as attempts, the Pydantic AI adapter, sync and async session parity, a CLI (`doctor`, `validate`, `replay`, `report`, `benchmark`), per-boundary coverage, RFC 8785 integrity, and the first measured benchmark baseline. The spec's own advice, which I agree with, is to stop after gate B with one real host instrumented before committing to the shared service.
