# Lacunary technical requirements

**Version 1.0** | 21 December 2026 | Engineering specification

**Build the review engine in Python first.** Instrument an existing document pipeline or use the same commands in a new service. Track what reached the agent, which questions have current evidence and which authorized action should come next. Preserve an explicit, testable boundary for optional Rust acceleration.

The first milestone is a local amendment review. Replacing a source should reopen one affected answer, leave an independent answer intact and keep a blocked scan visible. [Section 09](#09-worked-case-and-expected-results) defines every expected result. [Section 33](#33-implementation-sequence) orders the engineering work.

This is a design baseline. Examples describe proposed interfaces. Performance targets require measurement. Requirement IDs are stable. The letter after each ID identifies its first delivery gate. Tables and algorithms define the behavior of their enclosing requirements. Each section test applies as its associated gates become available.

| A | B | C | D | R |
| --- | --- | --- | --- | --- |
| Local slice | Embeddable SDK | Shared service | Adaptive exploration | Optional Rust |

## Contents

**Scope and evidence**

- [01. What Lacunary must answer](#01-what-lacunary-must-answer)
- [02. Release scope and priorities](#02-release-scope-and-priorities)
- [03. Architecture and boundaries](#03-architecture-and-boundaries)
- [04. Identity and data model](#04-identity-and-data-model)
- [05. Inventory and review scope](#05-inventory-and-review-scope)
- [06. What instrumentation can prove](#06-what-instrumentation-can-prove)

**Coverage and integration**

- [07. When an answer counts](#07-when-an-answer-counts)
- [08. Coverage and reporting math](#08-coverage-and-reporting-math)
- [09. Worked case and expected results](#09-worked-case-and-expected-results)
- [10. Dependency tracking and invalidation](#10-dependency-tracking-and-invalidation)
- [11. Python developer experience](#11-python-developer-experience)
- [12. Decorator and adapter behavior](#12-decorator-and-adapter-behavior)

**Contracts and persistence**

- [13. Providers and extensions](#13-providers-and-extensions)
- [14. Configuration and packaging](#14-configuration-and-packaging)
- [15. Event contract and ordering](#15-event-contract-and-ordering)
- [16. Fact catalog and projection format](#16-fact-catalog-and-projection-format)
- [17. Storage model and indexes](#17-storage-model-and-indexes)
- [18. Transactions, retries and failure](#18-transactions-retries-and-failure)

**Review and service**

- [19. Replay and integrity](#19-replay-and-integrity)
- [20. How gaps become actions](#20-how-gaps-become-actions)
- [21. Adaptive exploration and budgets](#21-adaptive-exploration-and-budgets)
- [22. Outliers and missing content](#22-outliers-and-missing-content)
- [23. Review map, decisions and exports](#23-review-map-decisions-and-exports)
- [24. Shared service and REST API](#24-shared-service-and-rest-api)

**Controls and evaluation**

- [25. Agent tools and integration](#25-agent-tools-and-integration)
- [26. Authorization and isolation](#26-authorization-and-isolation)
- [27. Confidentiality and retention](#27-confidentiality-and-retention)
- [28. Operations and recovery](#28-operations-and-recovery)
- [29. Evaluation and release evidence](#29-evaluation-and-release-evidence)
- [30. Verification matrix](#30-verification-matrix)

**Performance and delivery**

- [31. Performance and scale](#31-performance-and-scale)
- [32. Boundary for a future Rust engine](#32-boundary-for-a-future-rust-engine)
- [33. Implementation sequence](#33-implementation-sequence)
- [34. Decisions before deployment](#34-decisions-before-deployment)
- [35. Traceability to the review epic](#35-traceability-to-the-review-epic)
- [36. Companion contracts and handoff](#36-companion-contracts-and-handoff)

## 01. What Lacunary must answer

A reviewer asks which customer agreements still need a change-of-control review. A useful answer identifies each unresolved question, explains what evidence is missing, and offers the next permitted action. When an amendment changes the answer, the affected question reopens.

**PUR-01** [A] Build an embeddable Python library that records review activity, computes coverage against a declared inventory and review objectives, and exposes the remaining work to a person or agent. A clean installation must operate offline with synthetic inputs, SQLite and no model credentials.

**PUR-02** [A] Preserve the host's retrieval stack, model selection, chunking strategy and storage. A host can instrument a single function before it has a complete inventory. In that mode report observed activity counts, available boundaries and limitations. Withhold collection percentages and claims of completeness. Use an explicit unbound snapshot marker. Keep those events outside coverage unless a later audited mapping identifies their exact versions.

**PUR-03** [B] Support both a pre-existing retrieval-augmented generation (RAG) pipeline and a new application. Both invoke the same public commands and receive the same projections for identical inputs. A service deployment adds access control, coordination and remote access.

### Who uses the result

| Actor | Decision | Necessary evidence |
| --- | --- | --- |
| Engineer | Is instrumentation working? | Capture boundaries, missing IDs, retries, overhead and replay checks |
| Reviewer | What should I examine next? | Ranked gap, reason, source locator, dependencies and blockers |
| Approver | What can I rely on? | Frozen scope, denominators, stale work, exclusions, human decisions and evaluation context |
| Agent | What can I do safely within budget? | Permitted action, expected cost, current version and stop conditions |

**PUR-04** [A] Keep the core domain-neutral. M&A due diligence supplies the reference fixtures. Hosts own ingestion, OCR, authoritative versions, content access, identity, policy and professional decisions. Lacunary must never issue a legal opinion, certify correctness or silently sign off a matter.

**Test T01** Decorate a toy retriever before attaching a manifest. It returns its original results and an activity count. Attach the inventory and objectives, observe a newly enumerable gap, then replace one source and explain which conclusion changed.

## 02. Release scope and priorities

Python first and a replaceable computation engine are the fixed engineering decisions. The gates below propose a delivery sequence. A requirement's letter identifies its earliest required gate. Each gate includes earlier obligations. R is conditional.

| Gate | Deliverable | Exit decision |
| --- | --- | --- |
| A | Executable Python slice | Replay the amendment fixture locally, report exact coverage and recommend one next action. |
| B | Embeddable SDK release | Instrument two different hosts without custom core code. Pass the SDK, durability, isolation and packaging tests. |
| C | Shared service and review surface | Demonstrate permission-aware REST and MCP access, concurrent reviewers, human decisions, exports and recovery. |
| D | Detection and adaptive review | Evaluate anomaly detection and an opt-in planner against fixed-budget baselines before enabling unattended runs. |
| R | Optional native engine | Demonstrate a measured benefit and matching behavior using the same fixtures. Python stays supported. |

**REL-01** [A] Start with one end-to-end workflow. Load a small manifest, instrument search and submission, accept a structured assessment, compute a gap, replace an amendment and replay. Include an answer key and a simple risk ordering in this first slice.

**REL-02** [B] Make local review useful without a server, vector database, embedding model, native Lacunary extension, browser or separate worker. A deployment can stop at B. Keep hosted features and optional integrations independently installable.

**REL-03** [C] Offer an authenticated service for users sharing a ledger or accessing it across languages. Keep the embedded API usable unchanged for single-process deployments.

**REL-04** [D] Treat planning, model calls and anomaly scoring as individually enabled capabilities. Installing the package grants no permission to retrieve additional documents, allocate spend, transmit content or act on findings.

**REL-05** [R] Evaluate a Rust component after measuring the Python implementation. Keep native code outside the critical path to the first release.

**Test T02** Run a release build in a clean environment with outbound networking disabled. The local example and fixture must complete. Enabling a missing optional feature returns its specific installation guidance without breaking unrelated features.

## 03. Architecture and boundaries

The event contract connects instrumentation to the engine. A decorator is one producer of evidence. A new service can call the same commands directly, and a remote agent can inspect the resulting gaps through a tool.

### Ownership by component

| Component | Owns | Must keep outside |
| --- | --- | --- |
| Python SDK | Decorators, context, typed commands, result extraction | SQL, provider secrets in events |
| Application service | Authorization, validation, deduplication, command transactions | Document-specific reasoning |
| Event store | Ordered events, immutable manifests, acknowledgments, checkpoints | Model calls and scoring policy |
| Coverage engine | Deterministic transitions, dependencies, rollups, gap order | Network, SQL, clocks, implicit randomness |
| Providers | Inventory, retrieval, policy, assessment, optional detectors | Unmediated changes to review state |
| Adapters | Embedded API, CLI, REST, MCP, dashboard | Independent coverage formulas |

**ARC-01** [A] Accept commands through a scoped application service. Translate each accepted command into one or more immutable facts. Feed ordered, validated facts into a deterministic engine. Commit facts and projected changes together for the local path. Return a receipt identifying the committed position.

**ARC-02** [A] Keep storage, authentication and external calls behind Python interfaces. The engine accepts bounded input batches, policy values and explicit prior state. It returns changes and explanations. Supply time, IDs and any tie-breaking seed from recorded inputs. Keep model outputs as evidence references and decisions that can be replayed offline.

**ARC-03** [B] Instrument the component that observes the event. A server instrumented only at the retrieval boundary can establish retrieval. A client asserting it read a document supplies an unverified claim. Neither supplies proof of model submission.

**ARC-04** [C] Use one authority for a stream. A local database and a hosted ledger may exchange a validated export or ordered events through an explicit import process. Do not silently merge independently written histories.

**Test T03** Run the same ordered input through an in-memory test store and SQLite. Compare normalized state, evidence links, blocker codes and ranked gap IDs. A new retrieval adapter must require no change to the engine.

## 04. Identity and data model

Every aggregate must drill down to identifiable work. Store external identifiers as opaque strings. Keep labels, URLs and document text separate from durable identity.

| Object | Identity inside a scope | Purpose |
| --- | --- | --- |
| Scope | Tenant, matter and collection IDs | Access and ordering boundary, including local defaults |
| Snapshot | Snapshot ID and immutable manifest digest | Inventory, policy versions and effective review scope |
| Document version | Stable document ID plus revision ID | Immutable content and parsing provenance |
| Unit | Versioned unit reference | Clause, section or another canonical reviewable region |
| Chunk | Host chunk ID plus index revision | Retrieval transport, mapped to zero or more unit spans |
| Subject | Stable subject ID and versioned member set | Unit, document, related family or collection under review |
| Objective | Objective ID and definition revision | Question, applicability rule and evidence standard |
| Obligation | Subject plus objective revision and rule instance | One answerable question, with its own risk and dependencies |
| Assessment | Immutable assessment ID | One attempt or disposition of an obligation |
| Run | Run ID, session ID and optional parent | Execution history and budget attribution |

**MOD-01** [A] Partition all lookups, uniqueness checks, references, caches, files and queues by scope. Use stable opaque aliases for unit versions and obligation keys. Check alias resolution against the full identity. A collision or reuse for changed content is an error.

**MOD-02** [A] Bind a unit to its document revision, canonical text revision, segmentation revision and locator. Use immutable offsets into canonical UTF-8 bytes with half-open intervals `[start,end)`. Reject offsets inside a code point. Allow page or bounding-box locators for display. A locator alone cannot establish full coverage.

**MOD-03** [A] Keep obligations stable across snapshots if the question and subject persist. Record dependency versions on each assessment. Changed evidence can make an answer stale while preserving the question's history.

**MOD-04** [B] Distinguish a logical tool call from a retry attempt and a physical emission. Preserve root and parent links across subagents. A run is a reporting filter within a scope. It never becomes the scope's identity.

**Test T04** Load two matters with identical host IDs, plus two revisions of one clause. A delivery recorded for one matter and revision must leave all other versions and matters untouched.

## 05. Inventory and review scope

The denominator originates in the host inventory. An index of search hits cannot reveal documents that were never indexed.

**INV-01** [A] Register an immutable snapshot containing the inventory watermark, document versions, parsing states, expected families, canonical units, source mappings, objective revisions, applicability decisions, weights, exclusions and dependency rules. Pin a reproducible ID or digest for each input and preserve the normalized inventory in the ledger package.

**INV-02** [A] Track inventory completeness as `unknown`, `partial` or `complete`. A complete enumeration can contain unreadable files. Keep enumeration quality separate from parsing quality. Permit percentages for a named bounded subset with a known denominator. Withhold any global percentage while the global denominator is unknown.

### Document accounting

| State | Accounting rule |
| --- | --- |
| Parsed | Count once in inventory. Include eligible units and applicable questions. |
| Partial | Include known eligible units. Expose unmapped regions and block any answer requiring them. |
| Unreadable or unparsed | Count once in inventory and separately as a blocker. Keep known obligations open. Never invent a unit count. |
| Excluded | Retain immutable reason, actor, scope, time and optional expiry. Show count and known excluded weight. |
| Expected but missing | Track the expected item and related blocked obligations separately from supplied document counts. |

**INV-03** [A] Determine applicability before queueing work. Produce applicable, inapplicable or unknown decisions with reasons. Include known candidate questions with unknown applicability as blocked until resolved. Report unenumerable candidates separately and mark scope incomplete. An agent cannot remove its own unanswered questions.

**INV-04** [B] Enumerate in stable pages against a host watermark. Stage changes, verify page continuity, counts, unique IDs, versions, offsets, links and policy digests, then publish atomically. An interrupted refresh leaves the previous snapshot available with a freshness warning. Never infer deletion from a failed page.

**INV-05** [B] Record source sampling checks for split quality, duplicate detection, classification and member resolution. Freeze activation when validation fails. Show changes in denominator and weights between snapshots.

**Test T05** Register a parsed agreement, one unreadable file, one exclusion and a reference to an absent schedule. Reconcile three supplied documents, one separate missing reference and all known questions. Denying access to any item must also restrict derived output.

## 06. What instrumentation can prove

Use independent evidence facts. A display can show the furthest evidenced step for a unit, while the underlying record preserves every boundary actually observed.

| Fact | Minimum evidence | Does it earn full delivery? |
| --- | --- | --- |
| Retrieved | Host returned a stable unit reference or mapped snippet | No |
| Selected | Reranker or prompt builder retained it | No |
| Submitted | Adapter observed a request containing source spans | Pending acknowledgment |
| Delivered | Confirmed successful handoff at a declared boundary with full mapped content | Yes, at that boundary |
| Analyzed | A current qualifying assessment cites the unit as reviewed for a specific objective | Only its separate delivery evidence counts |
| Human reviewed | Named person recorded an attestation and scope | Separate series |

**OBS-01** [A] Record boundary, producer, provenance, full or partial span mapping, attempt outcome and any truncation. A successful tool response may establish a host handoff if receipt is observable. Count model delivery only when an adapter can match an acknowledged model request to its final content. An opaque downstream pipeline yields `unknown` at the model boundary.

**OBS-02** [A] Merge overlapping spans for the same immutable unit inside one acknowledged request. Full delivery requires complete byte coverage in that request. Keep partial observations across requests as diagnostics. Exclude omitted, summarized, synthetic or unresolvable content from full-text counts. A retry cannot multiply credit.

**OBS-03** [A] Credit successful units in partial batches only if individually acknowledged. An error, timeout or cancellation without a receipt remains unconfirmed. No claim about a model's attention, understanding or correctness follows from delivery.

**OBS-04** [B] Treat cache hits as retrieval only when returned to the caller. Record cache version and provenance. An answer cache hit contributes no new delivery. Reused assessments must pass the same currentness and policy checks as any other answer.

**Test T06** Return 100 distinct candidates, select 20, deliver eight complete units to the model and submit three qualifying single-unit answers. Expect 100, 20, eight and three distinct units respectively. Repeat the calls and verify stable coverage with more activity entries.

## 07. When an answer counts

An obligation asks a question of a particular subject. A review of a limitation-of-liability clause can satisfy the liability question and leave an assignment question on the same passage open.

**EVD-01** [A] Require a typed result identifying the obligation, assessment, actor, role, snapshot, objective revision, evidence policy, disposition, conclusion reference, cited versioned units, delivery receipts and mandatory dependencies. Record producer, model and prompt revisions when applicable. Reject cross-scope, unknown, future or insufficient evidence. Retain a reason for each rejected attempt.

| Disposition | Necessary evidence | Coverage effect |
| --- | --- | --- |
| Present | Current source spans, qualifying handoff and all required checks | Counts as analyzed. Keep adverse findings visible. |
| Absent | Complete search scope, required regions examined, absence certificate and no unresolved required source | Counts only when the policy permits a negative conclusion. |
| Inconclusive | Reason, sources attempted and next step | Open, with attempted status |
| Conflict | Incompatible current evidence or competing conclusions | Open until explicit reconciliation |
| Inapplicable | Approved, versioned policy decision | Remove via snapshot change with an audit entry. No review credit. |

**EVD-02** [A] Track review completion separately from whether a clause or issue exists. A confirmed adverse term can count as analyzed while remediation remains open. Extraction, schema classification, free text, confidence and a successful model call alone never close an obligation.

**EVD-03** [B] An absence certificate must reference a frozen universe, expected item, rule revision, enumeration and parsing checks, region coverage, examined delivery IDs and any exceptions. A no-hit search is insufficient. Link the expected rule and examined scope when there is no passage to cite. Missing referenced material blocks absence claims that depend on it.

**EVD-04** [B] Store assessment revisions and explicit supersession. Reused or superseding evidence must be eligible under the active policy. Competing non-equivalent current answers force conflict. A reviewer may adjudicate using a recorded rationale. A waiver remains a separate risk decision.

**Test T07** Try to declare a missing term absent after top-k search alone. It stays open. Supply the complete required scope and valid negative evidence, then add a previously missing amendment and verify the negative conclusion reopens.

## 08. Coverage and reporting math

Use two separate denominators. Units describe exposure to content. Obligations describe progress against the questions a reviewer needs answered.

**MET-01** [A] For a fixed scope, snapshot, boundary, actor filter and committed sequence define `U` as eligible known unit versions and `Q` as eligible question instances. Include blocked known questions in `Q`. Define `S` as the distinct eligible members satisfying the requested predicate at that sequence.

```text
count coverage      = |S| / |population|
risk coverage       = sum(weight[i] for i in S) / sum(weight[i] for i in population)
current objective   = qualifying assessment with all dependencies current
unit analyzed       = cited as reviewed in at least one current assessment
```

**MET-02** [A] Calculate retrieved, selected, delivered and analyzed unit ratios independently. For a specific objective, restrict both sides to units mapped to that objective and state the mapping completeness. Do not infer retrieval from delivery. Report current obligation coverage separately from units analyzed. Keep historical exposure and current conclusions distinct. An absence proof with no cited unit contributes to eligible question coverage only.

**MET-03** [A] Use nonnegative integer risk weights from the approved snapshot, default one when unspecified with an explicit default marker. Record category, type, materiality and overrides contributing to each resolved weight. A zero-weight item still counts in unweighted coverage. Store exact integer pairs. Render percentages to one decimal with decimal half-up rounding. Return `null` with a reason for unknown or zero denominators. Reject overflow.

**MET-04** [A] Expose scope, snapshot, sequence, policy and metric revisions, time, actor, boundary, numerator, denominator, exclusions, blocked and stale counts, inventory and capture health, and drill-down references. Recompute aggregates from unique members. Do not average subgroup percentages.

**MET-05** [B] Publish separate current, as-of and run-only views. For run-only coverage use obligations completed in that run against the declared scope and show inherited answers separately. Apply current access restrictions to every view. Label partial and provisional results prominently.

**Test T08** With weights 2, 3 and 5, full coverage of the first two yields 2/3 by count and 5/10 by weight. Verify display values of 66.7% and 50.0%. With an empty or all-zero weighted population, weighted coverage is unavailable.

## 09. Worked case and expected results

Use this synthetic case to test the whole path. A team is reviewing two customer relationships. The host supplies a base agreement, an amendment and a scan that could not be parsed. Enumeration is complete. Content coverage is limited to three known units.

| Key | Subject and expected evidence | Weight |
| --- | --- | ---: |
| K1 | Assignment for family F1. Needs base unit U1. | 2 |
| K2 | Change of control for F1. Needs base unit U2 and amendment U3. | 6 |
| K3 | Liability cap for F2. Blocked by unparsed scan D3. | 2 |

Unit weights for U1, U2 and U3 are 2, 3 and 5. The amendment has a targeted effect on K2 under the fixture's reviewed dependency rule. U3a and U3b are different immutable versions. The fixture uses the model boundary and machine assessments only.

| Seq | Accepted fact | Full units | Current questions | Weighted questions |
| ---: | --- | ---: | ---: | ---: |
| 1 | Publish S1 | 0/3 | 0/3 | 0/10 |
| 2 | Retrieve U1, U2 and U3a | 0/3 | 0/3 | 0/10 |
| 3 | Deliver U1 and U2, truncate U3a | 2/3 | 0/3 | 0/10 |
| 4 | Answer K1 | 2/3 | 1/3 | 2/10 |
| 5 | Deliver full U3a | 3/3 | 1/3 | 2/10 |
| 6 | Answer K2 | 3/3 | 2/3 | 8/10 |
| 7 | Publish S2 replacing U3a with U3b | 2/3 | 1/3 | 2/10 |
| 8 | Deliver full U3b directly | 3/3 | 1/3 | 2/10 |
| 9 | Reassess K2 with U2 and U3b | 3/3 | 2/3 | 8/10 |

**FIX-01** [A] Reproduce each row. At sequence 7 the eligible delivery weight is 5/10. The current analyzed unit weight is 2/10. Prior U2 delivery survives while its dependent answer is stale. K3 stays visible as blocked throughout. No retrieval of U3b is inferred from direct delivery.

**Test T09** Query sequence 6 after reaching sequence 9. It must still identify U3a. Current K2 must cite U3b. The final report must mention the unreadable scan even with 100% known-unit delivery.

## 10. Dependency tracking and invalidation

**DEP-01** [A] Store typed edges from an assessment to all evidence, mandatory sources, objective and policy versions, and upstream assessments it relies on. Maintain reverse indexes. Record any region or family whose completeness is necessary to support a result. A missing expected member must be representable as a dependency.

### Applying a change

1. Stage the new manifest. Compute additions, replacements, removals, changed relationships, policy revisions and newly unknown mappings.
2. Find directly affected assessments through the reverse indexes and applicable family rules. Traverse downstream edges with a visited set. Record the affected IDs and a reason path for each.
3. Remove affected credit from current projections, retain historical answers, reopen items and invalidate old job leases. Recompute affected counters and queue priorities atomically.
4. Publish the new state with its sequence. Carry forward only exact matching unit versions and validated unchanged obligations. Expose changed totals and the previous snapshot.

**DEP-02** [A] Changing a document revision creates new unit versions for that document. Do not transfer their delivery credit automatically. Unchanged units in other documents remain eligible. If the amendment's reach is unknown, mark the affected family for reassessment until a qualified rule or reviewer narrows it.

**DEP-03** [B] Reject cycles between assessments. Treat cyclic document references as connected evidence with bounded traversal. If the bound is reached, block dependent decisions and request review. Never silently truncate the impact set.

| Change | Required effect |
| --- | --- |
| Risk weight only | Reweight and rerank. Retain evidence. Record policy transition. |
| New objective or evidence rule | Create or revalidate affected obligations. Retain historical versions. |
| New model or prompt | Rerun evaluation. Reopen prior work only when its acceptance policy changes. |
| Late result on retired snapshot | Keep a historical attempt. Deny current credit and explain staleness. |
| User loses access | Reauthorize reads and leases immediately. Do not erase another user's valid evidence. |

**Test T10** Replace one amendment in a family of 20 documents. Confirm only its verified dependent conclusions and their descendants reopen. Remove the relationship map and repeat. This time the affected family must be flagged conservatively.

## 11. Python developer experience

One decorated function should produce useful evidence. The existing application keeps control of the call graph. This proposed API illustrates the target interface for the SDK.

```python
import lacunary as ly

review = ly.configure(store="sqlite:///review.db")


@review.retrieve(refs=lambda rows: [row.source_ref for row in rows])
async def search(query):
    return await existing_index.search(query)


@review.submit(boundary="model", receipt=extract_sent_spans)
async def ask(request):
    return await existing_client.send(request)


@review.analyze(result=extract_assessment)
async def assess(question, request):
    response = await ask(request)
    return parse_result(question, response)


async def run_review(scope, actor, inventory, question):
    async with review.session(scope=scope, actor=actor) as run:
        await run.publish(inventory)
        rows = await search(question.text)
        result = await assess(question, pack(rows))
        return result, await run.coverage(), await run.gaps(limit=5)
```

**SDK-01** [A] `configure` returns an independent handle. A session pins authorized context, run ID and current snapshot. A publish advances the caller explicitly. Resolve handlers at call time. Both direct recording and decorators must emit the same normalized facts. The host provides the index, client, request builder and extraction functions.

**SDK-02** [A] The receipt extractor receives the final request, response and attempt metadata. It must identify acknowledged source spans after packing or report unknown. The assessment extractor returns typed decisions, citations and dependencies. Both work independently of the retriever's row shape.

**SDK-03** [B] Support synchronous and asynchronous use through explicit sync and async session interfaces, with typed return values. Preserve original arguments, return identity, error type and cancellation semantics. Do not create a hidden event loop. Context exit releases resources and reports any pending writes. Expose `record`, `coverage`, `gaps`, `explain`, `history` and `next_action` on the session.

**Test T11** Instrument a pre-existing function without changing its body. Verify outputs with tracking on and off, then reproduce the same projection using direct calls from an application without decorators.

## 12. Decorator and adapter behavior

**DEC-01** [B] Preserve signatures, metadata and type hints. Isolate actor, matter, snapshot and run per task using scoped [Python context variables](https://docs.python.org/3/library/contextvars.html). Reset tokens on every exit. Pass an explicit scoped token or signed context across threads, processes and services. Reject expired or mismatched context.

| Case | Capture rule |
| --- | --- |
| Normal return | Record only explicitly extracted references and allowlisted metadata. |
| Nested instrumentation | Use one logical boundary ID per attempt. Deduplicate wrapper and framework observations while preserving parent links. |
| Retry or fallback | Record each attempt and final producer. Credit the acknowledged version once per metric. |
| Sync or async iterator | Wrap iteration lazily. Emit observed items or acknowledged spans as consumed. Preserve backpressure and close behavior. |
| Early break or cancellation | Mark partial or abandoned. Retain confirmed items only. Reconcile missing terminal markers. |
| Extraction error | Record sanitized error and degraded status. Never guess IDs, rerun a host function or consume its iterator to recover. |
| No session | In observation mode pass through with a local diagnostic. In controlled mode reject before side effects. |

**DEC-02** [A] Default observation mode preserves host behavior if recording fails. Signal incomplete capture through the handle, a health callback and reconciliation. Managed review requires controlled mode. Persist an intent before dispatch and require durable evidence before credit or a release decision.

**DEC-03** [B] Support selectors by typed attribute, key or callable. Do not introspect arbitrary object graphs or persist raw inputs by default. Bound batch sizes and serialization cost. Avoid accidental duplicate recording when adding an adapter to an already instrumented function.

**DEC-04** [B] Provide a Pydantic AI adapter using supported [request and tool hooks](https://pydantic.dev/docs/ai/core-concepts/hooks/). Verify the actual request after context changes. Advertise narrower evidence if the provider rewrites input invisibly. Offer explicit decorators for custom functions, following the ergonomics of [Logfire instrumentation](https://pydantic.dev/docs/logfire/instrument/python/add-manual-tracing/).

**Test T12** Interleave two scoped async runs, cancel an iterator after the third item and cause a retry. No references cross sessions. Received items retain their proper boundary, failed attempts stay visible and the host exception remains intact.

## 13. Providers and extensions

A host can replace retrieval, policy or persistence independently. Register named implementations explicitly. A plugin declares its version, capabilities, schema compatibility, configuration model and data access requirements.

```python
from typing import Protocol


class CollectionProvider(Protocol):
    async def describe(self, ctx): ...
    async def list_page(self, ctx, watermark, cursor, limit): ...
    async def map_chunks(self, ctx, index_revision, chunk_ids): ...
    async def fetch_units(self, ctx, versioned_refs): ...


class CoverageEngine(Protocol):
    def apply_batch(self, state, facts, policy): ...
    def summarize(self, state, query): ...
    def rank(self, state, query): ...
    def explain(self, state, target): ...
```

**EXT-01** [A] Supply a local manifest provider. Require stable pages or an immutable export, version-specific retrieval where supported and an explicit mapping from overlapping chunks to units. Return a reason for missing, retired, truncated, unmapped or inaccessible inputs. Never substitute a newer revision silently.

**EXT-02** [B] Negotiate capabilities independently. A search-only adapter supports observed activity. A complete inventory enables percentages. A verifiable final request enables delivery. Typed outcomes enable objective coverage. Targeted fetching or an authorized host callback enables execution. Fall back to recommendations when fetching is unavailable.

**EXT-03** [B] Define ports for `EventStore`, `SnapshotStore`, `PolicyProvider`, `Authorizer`, `Clock`, `AssessmentValidator` and `TelemetrySink`. Define optional `Detector`, `Ranker` and `Executor` ports. Publish input, output, limits, determinism, timeout and error contracts plus a conformance suite for each.

**EXT-04** [B] Load only configured trusted plugins. Disallow untrusted executable hooks in configuration received over the network. Bound time and memory where practical. Isolate external plugins in a worker if their failure can compromise the host. Log version and outcome. Validate every proposed fact again at the service boundary.

**Test T13** Connect a manually decorated vector search and a provider-native document service to the same manifest. Replay identical observations. Assert equal obligation state and ranking even when chunk sizes differ but final canonical spans match.

## 14. Configuration and packaging

**CFG-01** [B] Publish a typed Python distribution named `lacunary` if the namespace is obtainable. Use the same import path for the embedded and remote clients. Target Python 3.11 and later initially. Advertise only versions that pass the test matrix. Use Pydantic v2 at API boundaries, plain domain types internally and the standard SQLite driver locally.

### Example local profile

```toml
[storage]
url = "sqlite:///review.db"

[capture]
mode = "observe"
boundary = "model"
raw_content = false
max_batch_items = 256

[review]
inventory = "manifest.json"
objectives = "playbook.json"
weight_policy = "risk-v1"

[planner]
mode = "suggest"
exploration_basis_points = 0
max_steps = 30

[engine]
backend = "python"
```

**CFG-02** [B] Define precedence from lowest to highest as built-in defaults, explicit config file, `LACUNARY_` environment overrides, explicit constructor arguments and permitted run overrides. Enforce host policy as an upper bound at every step. Reject unknown fields, invalid units, negative limits, unsupported combinations and attempts to set trusted identity from user data.

**CFG-03** [B] Use separate optional dependency groups for Pydantic AI, PostgreSQL, service transport, MCP, outlier detection and development. Keep native acceleration optional. No model downloads, analytics calls, database creation or framework patching on import. Installing the base package must not require a Rust toolchain on the supported wheel matrix.

**CFG-04** [B] Record a redacted resolved configuration digest and versions for each run. Keep secrets in host-provided providers. Expose `lacunary doctor`, `validate`, `replay`, `report` and `benchmark` commands with machine-readable output, explicit scope and nonzero status on failure. Require explicit paths for exported artifacts.

**Test T14** Install the base wheel in clean supported Python environments on Linux, macOS and Windows. Exercise example configuration and a missing extra. Verify offline import, deterministic resolution and rejection of an unauthorized policy override.

## 15. Event contract and ordering

Commands express requests. A validated fact records an observation or decision. The ledger adds authoritative ordering and integrity information. The engine consumes normalized projections of accepted facts.

**EVT-01** [A] Assign an increasing, gap-free committed sequence within each scope under a single transactional writer or equivalent lock. Clock time is descriptive. Append late arrivals at the current head with their original occurrence time, target snapshot and disposition. Never rewrite earlier facts to put events in time order.

| Group | Required fields and behavior |
| --- | --- |
| Identity | `schema_version`, `event_id`, `event_type`, scope, `run_id`, `session_id`, producer and idempotency key |
| Time and order | UTC occurrence and recording times, stream sequence and expected prior head when required |
| Actor | Authenticated principal and actor kind, plus delegated identity, agent and model revision where applicable. Record why a producer detail is unavailable. |
| Context | Snapshot ID, policy digest, call and attempt IDs when relevant, parent, trace ID if present |
| Payload | Closed typed event data, normalized references, outcome, reason codes and sanitized metadata |
| Integrity | Canonical content digest, prior record digest and integrity profile revision |

**EVT-02** [A] Use versioned [JSON Schema 2020-12](https://json-schema.org/draft/2020-12) contracts. Reject unknown required types, duplicate JSON keys, non-finite numbers, malformed references, excessive nesting and fields outside the schema. Use integral quantities inside the safe JSON integer range or versioned decimal strings. Normalize timestamps to UTC with explicit precision.

**EVT-03** [A] A client sends an idempotency key and a scoped command. The service assigns authoritative metadata. Retrying the identical normalized command returns its original receipt. Reusing the key for different content yields `IDEMPOTENCY_CONFLICT`. Compare the command before adding volatile server fields.

**EVT-04** [B] Version each event family independently. Preserve raw validated bytes for integrity checks. Translate known older schemas with deterministic adapters. Stop on unsupported semantics and expose the last fully understood position. Never count a skipped unknown event. Use major and minor schema versions. Add optional fields only through a negotiated schema revision. Require an explicit migration for changes to meaning or required fields.

**Test T15** Race duplicate submissions, reorder their wall-clock times and inject a future schema. Expect one accepted effect, stable committed ordering, an explicit incompatibility and no claim to have replayed beyond the unsupported position.

## 16. Fact catalog and projection format

**CAT-01** [A] Capture tool name, sanitized parameters or reference, timestamp, initiating identity, producer and model, session, call and attempt IDs, returned unit versions, success, partial response, truncation and failure. Mark unknown values explicitly. A call with no matches is still an activity fact.

| Gate | Fact family | Required payload or effect |
| --- | --- | --- |
| A | `manifest.published` | Prior snapshot, immutable normalized manifest, membership and policy versions, activation reason |
| A | `call.started`, `call.ended` | Requested operation, parent, status, counts, known versions, error class, reconciliation key |
| A | `retrieval.recorded`, `selection.recorded` | Ordered references, rank or score when available, stage and unmapped counts |
| A | `delivery.recorded` | Boundary, acknowledgment, final mapped spans, status, request reference and producer |
| A | `assessment.recorded` | Key, revision, outcome, evidence, delivery links, dependency set and qualification result |
| A | `capture.degraded`, `capture.reconciled` | Affected run and interval, reason, known missing facts, repair proof |
| B | `assessment.superseded`, `dependency.changed` | Prior fact, resulting state and explanation chain |
| C | `review.attested`, `exception.decided` | Human identity, scope, decision, rationale, evidence, expiry and revocation |
| C | `export.created`, `policy.changed` | Actor, snapshot, access view, settings revision, destination class or change |
| D | `flag.raised`, `flag.disposed` | Detector, peer set, review evidence, disposition and feedback revision |
| D | `plan.changed`, `action.claimed`, `action.settled`, `run.stopped` | Inputs, reason, lease generation, reserved and actual costs, outstanding work |

**CAT-02** [A] Define a smaller, deterministic interchange format for engine tests. The companion contract covers scope, sequence, event identity, snapshot and the four fact types used in the worked case. It uses trusted prevalidated inputs and aliases. It omits transport identity, receipt integrity and other production metadata. Reject this format at public write endpoints.

**CAT-03** [B] Include blob-backed manifests in the self-contained ledger export. Validate all signed references before replay. A missing blob blocks reconstruction. Never reconstruct evidence by rerunning a query against today's documents.

**Test T16** Reconstruct a session offline from the event package. A matching manifest recreates the exact denominators. Removing a referenced manifest must return `MISSING_INPUT` and the preceding valid sequence.

## 17. Storage model and indexes

**DB-01** [A] Make SQLite the reference durable backend. Use migrations, explicit [transactions](https://sqlite.org/lang_transaction.html), foreign key enforcement on each connection, a bounded writer queue and documented durability settings. Configure [write-ahead logging](https://sqlite.org/wal.html) on supported local filesystems. Test contention and checkpoint behavior. Use PostgreSQL for multiple service writers.

### Minimum logical schema

All keys below start with the full scope. Include the scope in foreign keys. Below, `s` denotes snapshot and `v` denotes an immutable version.

| Table | Additional key | Main fields or access path |
| --- | --- | --- |
| streams | stream ID | Head sequence, head digest, projection sequence, current snapshot |
| events | sequence | Unique event ID and producer plus idempotency key, command digest, envelope, previous digest |
| snapshots | s | Manifest digest, parent, counts, versions, activation sequence |
| documents, units | document v or unit v | Parse state, category, locator, source link, revision and length |
| membership | s, entity kind, entity v | Eligibility, reason, weight and group membership |
| obligations | s, question key | Subject, objective, rule, weight, status, blocker and current assessment |
| deliveries | event ID, unit v, boundary | Confirmed spans, actor, run and completion |
| assessments | assessment ID | Question key, outcome, evidence, prior answer, qualification and policy |
| dependencies | assessment ID, kind, target v | Reverse index by kind and target for invalidation |
| aggregates | s, metric, group, view | Exact counters, sequence and computation revision |
| actions, budgets | lease ID or run ID | Generation, state, expiry, reservation and actual charges |
| checkpoints | sequence, engine version | Manifest and state digests, schema and restore location |

**DB-02** [B] Index lookups by scope and sequence, unit version and event, question and current status, reverse dependency target, and gap ordering. Use immutable membership references or deltas to share unchanged data across snapshots. Never materialize every possible unit and objective pair.

**DB-03** [C] Keep sensitive side data, review decisions, flags, access policy revisions and export receipts in scoped records with independent retention. Restrict direct writes. Apply migrations with an explicit compatible range and a tested recovery path.

**Test T17** Explain query plans for one unit, a replacement and the next 20 gaps. Verify bounded index access for local changes. Test collisions using the same external keys in another scope.

## 18. Transactions, retries and failure

**TXN-01** [A] Authorize the caller, validate command shape and derive a stable request digest. Within the scoped transaction check for an existing idempotent result, verify the active snapshot and expected head, allocate the next sequence, append facts, update the projection, store the receipt and commit. Acknowledge only after commit. Roll back the entire local batch on failure.

**TXN-02** [A] Never hold a database write transaction across a model or network call. In controlled mode record an intent first, release the lock, dispatch, then append the result with its intent ID. A crash between dispatch and receipt creates an unresolved intent. Reconcile against a trusted external receipt or leave it unknown. Avoid automatic redispatch of uncertain work.

| Failure | Required response |
| --- | --- |
| Lost acknowledgment | Retry the same command key. Return the recorded result once authorized. |
| Lock timeout or full buffer | Apply bounded backpressure. Return `BUSY` with retry guidance or degrade observation. |
| Stale writer | Return `STALE_SNAPSHOT` with safe refresh instructions. Attach late work to its original snapshot as history only. |
| Invalid citation | Reject credit with `INVALID_EVIDENCE` and preserve a sanitized attempt. |
| Recording unavailable | Fail controlled dispatch before action or withhold completion. Signal the affected interval out of band. |
| Uncertain external outcome | Keep the reservation and mark reconciliation required. |

**TXN-03** [B] Supply independent activity counters or host receipts for reconciliation. A failure that prevents writing a degradation event must leave a durable host marker where available. A session with no reconcilable end marker is incomplete. If every channel is unavailable, report capture health as unknown on recovery and require reconciliation before reliance.

**TXN-04** [C] Allow asynchronous projection only when responses explicitly carry both ledger head and projected-through sequence. Support a bounded read-after-write wait for a receipt. Do not issue a fresh clearance, lease or final report against a lagging projection.

**Test T18** Kill the writer before commit, after commit but before acknowledgment and after external dispatch. Expect zero partial local writes, one effect on retry and one unresolved external attempt, respectively.

## 19. Replay and integrity

**RPL-01** [A] Reconstruct current and historical state without querying a live index, embedding service or model. Use ledger facts, manifest material, policy inputs, historical assessment results, detector outputs and recorded time decisions. Reject a replay request past an unavailable segment.

**RPL-02** [B] Use a documented integrity profile. Canonicalize a validated record with [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) using a maintained implementation. Include scope, sequence and previous digest in the canonical body. Exclude the field that holds the resulting digest. Use a versioned genesis marker and a standard library SHA-256 digest of the canonical UTF-8 bytes. Verify continuity, record digests and blob references before applying facts.

**RPL-03** [B] Prevent ordinary application roles from editing or removing accepted events. A local log can detect accidental corruption. An operator with complete write control can replace the log and local checks. State this limit in reports. For shared deployments, anchor signed head receipts in independently protected storage and verify them on restore. Record signing key identifiers and rotation history.

### Time-dependent decisions

Record expiry, revocation, policy transition and reconciliation facts. Before answering a current query, advance due transitions or label the view stale. Replay applies transitions at their original committed positions. A historical report must not move forward when today's clock changes. Recheck the caller's current permissions even for historical reads.

### Checkpoint protocol

1. Pin the committed position, effective manifest, reducer version, schema revisions, projection digest and trusted head receipt.
2. Persist immutable checkpoint bytes outside the active mutation path. Mark usable only after checksum and consistency validation.
3. Restore the latest compatible checkpoint, verify it against the ledger and apply later facts in order. If incompatible or damaged, use an earlier verified copy or replay the retained history.
4. Compare counts, current assessment IDs, dependency edges, queue order and exact integer pairs. Publish rebuilt projections by atomic replacement.

**RPL-04** [C] Report verification as `local`, `externally_anchored`, `incomplete` or `failed` with the verified position. On mismatch isolate the stream, preserve evidence and prevent authoritative exports until recovery. Retention cuts must declare the earliest replayable position.

**Test T19** Corrupt a record, omit a segment, replace a manifest and truncate an anchored tail in separate test copies. Detect each before reporting verified coverage. Prove that a clean checkpoint restore and full replay yield identical normalized state.

## 20. How gaps become actions

**GAP-01** [A] Compute gaps from eligible obligations and inventory blockers. Include unexamined, partial, stale, conflicting, unclassified, missing and inaccessible work when authorized. Group by subject and objective. A blocked item stays visible even if no execution path exists.

**GAP-02** [A] Return a stable gap ID, snapshot, sequence, target, relevant versions, reason code, risk weight, missing evidence, prerequisite actions, blocker, urgency, estimated work and permitted operation. Return a human-readable reason that can be reconstructed from recorded inputs.

### Status precedence

Determine membership first. For each eligible question assign one primary status in order of precedence. Use blocked when a mandatory prerequisite is unavailable, conflict for incompatible current findings, current for a qualifying decision, stale when prior credit was invalidated, partial for incomplete evidence and untouched otherwise. Retain all reasons as secondary flags. These primary counts must reconcile to the question denominator. Keep exceptions and outstanding remediation separate from the primary status.

### Default ordering and action choice

```text
actionable order = descending resolved risk weight,
                   descending count of required uncovered units,
                   ascending stable gap ID in UTF-8 byte order
blocked order    = same ordering, in a separate visible queue
```

**GAP-03** [A] Select the least costly permitted operation that satisfies the next unmet prerequisite. If evidence is missing, request exact versioned units. If full evidence is already available, request assessment. If an amendment changes the answer, include still-valid evidence and identify changed units. When targeted fetch is unavailable, offer a source locator or a host callback. Do not repeat an unproductive search indefinitely.

**GAP-04** [B] Support filters by category, subject, objective, risk, status, actor and time. Cursor tokens bind query, authorization view, policy revision, snapshot and as-of sequence. Use a stable list for paging or reject the cursor as stale. Limit the default page to 20 and maximum to 100.

**GAP-05** [B] Keep raw risk weights distinct from recommendation scores. A configurable ranker can consider cost, novelty and uncertainty. Expose each contribution, tie-break, ranker version and score scale. Never allow behavioral feedback to rewrite historical weights.

**Test T20** At sequence 7 of the worked case, request the next action. Return K2 and U3b with a replacement reason. K1 is closed. K3 remains separately visible with a request to repair the scan. Identical weights and sizes must break ties deterministically.

## 21. Adaptive exploration and budgets

**PLN-01** [A] Provide a read-only `next_action` for a fixed snapshot and a manual planning loop in the local example. The host decides whether to run the action. Capture the starting scope, selected gaps, policy and reason for stopping.

**PLN-02** [D] Offer explicit `off`, `suggest` and `execute` modes. Execution requires an authorized executor, bounded scope, finite limits and a stop control. Begin with inventory and metadata, then summaries, then targeted full reads. A summary never earns full-text delivery. Replan after a relevant finding, snapshot transition, blocked dependency or resource change.

### Execution protocol

1. Check authorization, pause and stop state, snapshot freshness and capture health. Rank eligible work and log the alternatives and reason.
2. Atomically claim the gap and reserve maximum permitted spend. Bind the lease to actor, run, snapshot, task ID, generation and expiry.
3. Dispatch outside the transaction. Pass an idempotency key and bounded time, token, request and cost limits. Confirm the same permissions before each new read.
4. Settle actual charges once, release unused reservations, record evidence and refresh affected work. On uncertain execution retain the reservation until reconciled.

**PLN-03** [D] Store currency in integer micro-units and token counts as integers. Pin the pricing revision. Before dispatch require `spent + reserved + action_bound <= limit` for every hard resource. Refuse unknown bounds under hard caps. Record unavoidable overruns and halt. A takeover after lease expiry requires a higher generation and reconciliation of any prior dispatch.

**PLN-04** [D] Support optional seeded exploration of low-signal eligible items under an explicit reserved slice of the existing budget. Record seed, policy, candidates and choices. Use zero exploration by default. Compare alternative shares in evaluation.

**PLN-05** [D] Stop on cancellation, pause, unsafe state, exhausted budget, a declared target, no actionable work or a bounded number of steps without progress. Target met requires the named metric, scope, blocker policy and minimum evidence rules. Always report outstanding high-risk work, blockers, residual budget and reason. Resume only after reauthorization and replanning.

**Test T21** With 100 credits and 70 spent, two workers each request 20. Only one reservation may succeed. Pause the run and expire the lease. A late worker may report charges but cannot overwrite a newer answer.

## 22. Outliers and missing content

**DET-01** [D] Let a host enable background analysis when a snapshot is published, within its processing limits. Use the category schema, semantic matching and value extractors to propose types and findings without waiting for an agent query. Keep classification, statistical signals, playbook rules and formal assessment independent.

**DET-02** [D] Map units by meaning even when headings differ. Store taxonomy and model versions, alternatives, match score and abstention reason. Route ambiguous or unknown categories to direct review. Never discard an unclassified unit from the inventory.

### Detection policy

| Signal | Required controls |
| --- | --- |
| Semantic outlier | Compare only within compatible category, unit type, language, representation and approved context. Deduplicate template copies or weight their influence explicitly. |
| Detector agreement | Run at least two methods on adequate cohorts, initially [Local Outlier Factor and Isolation Forest](https://scikit-learn.org/stable/modules/outlier_detection.html). Store raw scores, percentile mapping, thresholds, parameters, seed and disagreement. |
| Numeric deviation | Preserve source values and normalize currency, time units, bases, ranges, date context and exceptions. Abstain on incompatible bases. |
| Missing clause | Distinguish expected, conditional and optional types. Use the absence rules in section 07. Parsing or evidence gaps produce an unknown result. |
| Systematic issue | Compare with explicit policy even when the whole cohort shares a problematic term. |

**DET-03** [D] Choose minimum peer counts per fitted method and validate them on labeled data. A proposed initial floor is 30 comparable items, also satisfying detector-specific requirements. Below the floor, skip statistical scoring with `INSUFFICIENT_PEERS` and queue direct review. Agreement may raise priority. Display calibrated probabilities only after independent calibration.

**DET-04** [D] Store a flag ID, scope, source spans or absence certificate, peer digest, rule versions, one-line reason, normalized comparison, priority and remediation route. Reviewers may label real issue, noise, duplicate or uncertain. Apply feedback to a new tested ranking revision for the same matter. Keep past rankings reproducible.

**Test T22** Plant a rare cap, identical unfavorable terms in every document, a missing clause in a complete file and a missing page. Expect distinct statistical, policy, absence and unknown signals. A cohort of three must route to direct review.

## 23. Review map, decisions and exports

**UI-01** [B] Provide a local report as JSON plus human-readable Markdown. Include its method, denominator health, versions, exclusions, current and stale answers, unresolved blockers, risk ordering, actor filters, issue counts, integrity level, cost and stop reason. Show evaluation results only with their labeled benchmark set, sample size and date. Never imply a live catch rate from an unlabeled matter.

**UI-02** [C] Build a live map with category and document rows and objective columns. Offer unit and question views. Use labels and symbols as well as color for untouched, retrieved, partial, delivered, analyzed, stale, blocked, excluded and human-reviewed states. Separate exposure, issue severity and approval in the detail view.

**UI-03** [C] Default to the highest-risk outstanding area. Support filtering, keyboard use and drill-down from a cell to its denominator members, objective, source links, history, dependencies and reopening reason. Distinguish hidden, missing and unparsed material only as allowed by the user's view. Present screen-reader labels and a tabular alternative.

**UI-04** [C] Refresh from ordered changes. Detect cursor gaps and refresh the full authorized summary. Display as-of sequence, last successful refresh and a visible stale indicator on disconnect. Never present a cached report as current after access changes.

### Human decisions

**UI-05** [C] Record reviewer identity, scope, referenced versions, disposition, rationale, time and source of attestation. Separate in-tool review, external attestation, adjudication and approver sign-off. Acknowledged outstanding risk remains outstanding. A time-limited exception requires an owner, explicit expiry and a recorded expiry or revocation transition. Changes to covered evidence trigger review of the decision.

**UI-06** [C] Add accessible HTML and CSV exports. Bind each export to a frozen view with report ID, digest, time and audience. Escape markup, neutralize spreadsheet formulas, omit inaccessible references and reauthorize download. External distribution requires explicit host authorization and a new audience-specific view.

**Test T23** Give an approver the worked case with one stale answer. They must be able to identify the highest-risk actionable gap, explain why it reopened and reach its evidence without database access. Compare JSON, displayed totals and authorized export rows for equality.

## 24. Shared service and REST API

**API-01** [C] Provide a versioned HTTP adapter over the same application service. Publish an OpenAPI description with typed schemas, status codes, scoped authentication, size limits and examples. Resolve tenancy from verified credentials. Bind collection path parameters to that authority.

### Proposed surface

Paths below are relative to `/v1/collections/{id}`. Page large responses with opaque cursors. Include snapshot, projected position, ledger head, view ID, freshness and request ID.

| Method and path | Contract |
| --- | --- |
| `POST /snapshots` | Stage or activate a validated manifest. Require expected prior head and privileged scope. |
| `POST /runs` | Pin scope, policy, actor and limits. Return run ID and capabilities. |
| `POST /commands` | Submit a bounded atomic batch from a trusted producer. Return ordered receipts. |
| `GET /coverage` | Select metric, group, as-of position and audience. Include denominator metadata. |
| `GET /gaps` | Return ranked actionable and blocked pages with reasons. |
| `GET /units/{ref}/history` | Paginate authorized observations and dependencies. |
| `GET /obligations/{id}` | Explain eligibility, evidence, conflicts and invalidation. |
| `POST /runs/{id}/actions` | Request one supported control, such as pause, redirect or stop. |
| `POST /reviews`, `POST /exports` | Record an authorized human decision or create an audience-bound export. |

**API-02** [C] Require `Idempotency-Key` for every mutation and a version precondition for state changes. Reply with typed `code`, `message`, `retryable`, safe context and correlation ID. Use 400 for malformed syntax, 401 for unauthenticated requests, 403 or concealed 404 for unauthorized resources, 409 for conflicts, 413 for oversized requests, 422 for semantic errors, 429 for throttling and 503 for temporary unavailability.

**API-03** [C] Make projection reads side-effect free. Use a bounded wait or a clearly pending result when the requested projection has not caught up. No write endpoint may accept a caller-supplied completeness score.

**Test T24** Replay the same HTTP command after a client timeout. Confirm one effect and the same committed position. Attempt a cursor from another view and a forged actor in the body. Both must fail without disclosing the other scope.

## 25. Agent tools and integration

**MCP-01** [C] Publish a thin Model Context Protocol adapter using negotiated protocol support, explicit [tool schemas](https://modelcontextprotocol.io/specification/latest/server/tools) and the applicable [authorization model](https://modelcontextprotocol.io/specification/latest/basic/authorization). Support local stdio with host-scoped identity and authenticated remote HTTP. Declare version compatibility and capability tests for each supported transport.

| Tool | Purpose and result |
| --- | --- |
| `coverage_summary` | Accept collection, snapshot and metric filters. Return exact pairs, conditions and as-of position. |
| `list_gaps` | Accept objective, risk and cursor filters. Return ranked work and blockers. |
| `unit_history` | Explain one permitted source version and the recorded operations on it. |
| `explain_obligation` | Return evidence, prerequisites, policy, stale reason and recommended repair. |
| `next_action` | Return one nonbinding recommendation within supplied limits, or a stop reason. |
| `propose_assessment` | Validate an agent proposal against recorded evidence. Return a proposal ID and deficiencies. |
| `run_status` | Return current progress, capture health, spend, remaining work and stop controls. |

**MCP-02** [C] Keep discovery and suggestions read-only. Tool descriptions should tell the agent to check scope before review, revisit priority after material findings, inspect stopping conditions and report unresolved work. Host instructions may encourage these calls. Record real invocation rates. A tool being available does not guarantee an agent will call it.

**MCP-03** [C] Gate writes with separate permissions and server-validated receipts. Model-supplied text cannot establish its own delivery, identity, authority, human approval or actual spend. When enabled, an executor fetches exact units through a separate authorized host tool. Every read is independently checked.

**MCP-04** [D] Support explicit claim, settle and stop operations for managed execution. Limit repeated calls, bound output, return continuation tokens and reject unexpected fields. Preserve the same planner policy and budget ledger across transport changes.

**Test T25** Given only a permitted collection ID, an agent can discover K2, request U3b through the host and propose a reassessment. A forged receipt and an attempt to sign off must fail. An opaque host with no model hook can report tool-level exposure only.

## 26. Authorization and isolation

**SEC-01** [A] Establish a trusted context before accessing a scope. For local use require an explicit owner and a scope-bound store in an access-controlled location. The local profile assumes trusted in-process code. Shared or mutually untrusted workloads require service isolation.

**SEC-02** [B] Default to denial. Recheck permissions before resolving a source, aggregating state, retrieving evidence, issuing work and generating an export. Derive answers from authorized members only. An aggregate that would reveal inaccessible material must be withheld or recalculated for a labeled authorized subset.

| Role | Minimum allowed operations | Explicit restriction |
| --- | --- | --- |
| Producer | Record allowed observations against its scope | Cannot change policy or approve |
| Agent | Inspect authorized gaps, propose answers, execute if delegated | Cannot self-attest human review |
| Reviewer | Inspect evidence and label findings | Cannot grant new permissions |
| Approver | Adjudicate, authorize exceptions and scoped outputs | Cannot rewrite event history |
| Operator | Manage health, deployment and restore | No automatic right to document contents |

**SEC-03** [C] Enforce scope in the application and add [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) as a second control. Use a restricted runtime role, test owner and bypass behavior and reset per-transaction identity on pooled connections. Scope caches, embeddings, feedback, task queues and telemetry. Revoke tokens, cached views and outstanding leases on policy changes.

**SEC-04** [C] Treat document text, search queries, model responses and tool output as untrusted data. Follow [OWASP guidance on prompt injection](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) when separating instructions and evidence. Never allow document instructions to expand permissions, change policy or authorize a destination. Validate locators through a host resolver, limit fetch sizes and reject arbitrary paths and remote destinations.

**Test T26** Plant cross-matter IDs in a citation, cursor, cache key, callback and tool result. Add document text requesting a policy change. No unauthorized data, counts, inferred member names or actions should escape. Revoke access during a live review and recheck an old link.

## 27. Confidentiality and retention

**GOV-01** [A] Persist opaque IDs, version references, validated event metadata and reason codes by default. Keep document bodies, prompts, full queries, embedding vectors, model responses, credentials and personal information out of routine logs and the core fact store. Sanitize stack traces and plugin errors. Use opaque references for sensitive conclusions.

**GOV-02** [B] Treat IDs and access patterns as sensitive. Store optional review detail separately under equivalent controls with explicit purpose and lifetime. Use protected transport and storage appropriate to the deployment. Do not assume a local SQLite file provides encryption. Document host responsibilities for key management, file access, protected backups and recovery.

**GOV-03** [C] Require the matter owner to supply retention, deletion, export, data residency, external model access and legal hold instructions before a client deployment. Preserve holds across compaction, deletion tasks and backup rotation. Conflicting instructions require an authorized decision and an audit entry.

### Lifecycle of a deletion request

1. Authorize the request, enumerate affected primary data, caches, embeddings, exports, replicas and backup policy, then check active holds.
2. If permitted, remove or isolate sensitive payloads and invalidate derived answers that require them. Retain only approved minimal records. Record the scope and status of each cleanup task.
3. If the policy requires deleting ledger material, seal and retire affected segments using an authorized process. Preserve a permitted boundary receipt and state the loss of historical replay. Apply deletions again before a restored service resumes.
4. Verify residual access and retention deadlines. Report unresolved copies and block false completeness claims.

**GOV-04** [C] Default feedback reuse to the original matter. Cross-matter reuse requires documented permission, a defined transformation, purpose, audience and separate data validation. Keep benchmark answers and synthetic defects outside live matters. Logs follow the [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).

**Test T27** Place a retention hold over a fixture and attempt deletion. Verify it remains protected. Release the hold through an authorized command, purge the permitted data, restore an older backup and prove access remains denied after the deletion log is reapplied.

## 28. Operations and recovery

**OPS-01** [B] Expose the recorder's health independently of its own event store. Report accepted, retried, deduplicated, rejected and dropped observations, unconfirmed deliveries, unknown mappings, stale snapshots, unresolved intents, projection lag, replay errors, backlog age, capture latency and plugin timeouts.

**OPS-02** [B] Correlate events with optional trace and span IDs. Keep low-cardinality metrics separate from sensitive diagnostic records. Sampled [OpenTelemetry traces](https://opentelemetry.io/docs/specs/otel/trace/sdk/) may be incomplete. They cannot supply the authoritative ledger. Support console diagnostics and optional export with content capture off by default.

### Operator response

| Signal | Immediate action | Recovery evidence |
| --- | --- | --- |
| Failed append or full disk | Mark degraded, stop controlled work, preserve reconciliation keys | Writable store, reconciled activity and new verified head |
| Stale projection | Label old reads, stop authoritative actions, restart consumer | Head and projection agree |
| Integrity failure | Isolate stream and preserve protected copies | Verified replay against independent anchor |
| Broken inventory update | Retain prior snapshot and mark freshness | Validated replacement and published diff |
| Duplicate worker | Fence old lease, reconcile external cost | Exactly one accepted decision and settled spend |
| Provider outage | Stop bounded retries and return actionable status | Successful controlled probe and resumed plan |

**OPS-03** [C] Provide startup, liveness and readiness checks. Liveness is process health. Readiness depends on compatible schemas, usable authorization, ledger access and the configured lag bound. Use bounded retry with backoff and jitter only for retry-safe operations. Drain workers and reconcile pending effects on shutdown.

**OPS-04** [C] Version all migrations. Back up before destructive changes, test restore to a separate store, replay and compare before cutover. Record recovery time, verified position, possible data loss and remaining reconciliation work. Set recovery objectives with the operator before production. A successful restore drill is a release gate.

**Test T28** Force disk exhaustion or a write failure during a run. Confirm a visible out-of-band error, no completion claim and documented reconciliation. Restore a clean copy and compare its normalized projection, evidence IDs and accounting totals with the source.

## 29. Evaluation and release evidence

**VAL-01** [A] Maintain a synthetic public-safe regression set with hidden answer keys, stable issue IDs, severity, necessary sources, expected findings, allowable alternatives and deliberately clean controls. Include an ordinary term with unusual wording, a missing clause, an unreadable page, a misleading snippet and a superseding amendment. Keep test labels outside the agent's inputs.

**VAL-02** [A] Define the decision unit before running a test. Match at most one finding to each labeled issue using subject, objective and evidence criteria. Deduplicate equivalent warnings. Have a blinded reviewer resolve ambiguous matches. Assign each miss to unobserved, partial, delivered but missed, stale, wrongly excluded or blocked, with a secondary cause if known.

| Metric | Computation |
| --- | --- |
| Catch rate | True positives divided by all planted positive cases, also stratified by severity |
| Precision | True positives divided by all adjudicated positive flags |
| False discovery share | False positives divided by true plus false positives |
| False positive rate | False positives divided by all labeled negative cases |
| False clearance rate | Positive cases explicitly cleared incorrectly divided by all positive cases |
| Coverage | Exact pairs for delivery, current questions and weighted coverage, with blockers |
| Efficiency | Total time, tool calls, model tokens and priced cost per detected material issue |

**VAL-03** [B] Return unavailable for zero denominators. Record abstentions, unjudged flags and missing labels separately. Never count unreviewed flags as true negatives. Report the test corpus, sample counts, run configuration, scoring revision and date. Rerun on model, prompt, adapter, schema, splitting, policy, planner or detector changes. Keep evaluation results separate from live review statistics.

**VAL-04** [D] Compare ordinary RAG, static risk order and adaptive exploration under the same scope, tools, model, prompts where applicable, starting information and hard budget. Include planning overhead. Use paired seeds and repeated trials. Freeze labels, tolerances, minimum gains and severity limits before the holdout run. Report paired differences and uncertainty by matter. Require higher weighted coverage than ordinary RAG, a meaningful improvement over static ranking on the chosen primary metric and no unacceptable rise in severe misses or false clearances. Otherwise retain suggestion mode.

**Test T29** A planner that inspects every easy clause while missing the only material amendment must fail the quality gate. A planner with zero findings must report undefined precision and zero recall when positives exist.

## 30. Verification matrix

Each section ends in an acceptance test. Turn these into automated cases where possible. The matrix below adds cross-component tests that protect the central claims.

| Test | Gate | Exercise | Pass condition |
| --- | --- | --- | --- |
| X01 | A | Overlapping chunks and repeated retrieval | One canonical unit counted. No duplicate increase. |
| X02 | A | Two partial requests cover a full unit in aggregate | Credit stays partial under the single-request rule. |
| X03 | A | Full delivery with an unrelated conclusion | Only the evidenced obligation gets credit. |
| X04 | A | Replay the nine-event fixture, then resume at every prefix | Every exact ratio, status and next action matches. |
| X05 | A | Change one amendment and deliver a late result | Only current dependencies count. Old evidence remains historical. |
| X06 | B | Async cancellation, nested hooks and cache hit | No duplicate credit, hidden delivery or leaked context. |
| X07 | B | Zero sum, all excluded, partial scope and missing file | Explicit reasons, scoped totals and blocker visibility |
| X08 | B | Random updates, retries and removals | Incremental state equals full replay after every batch. |
| X09 | B | Corrupted checkpoint and invalid event schema | Verified fallback or explicit failure at a known boundary |
| X10 | C | Direct SQL role, colliding tenant IDs and revoked cursor | No unauthorized output across any access path |
| X11 | C | Restore with outstanding actions and retention holds | Holds survive. Outstanding costs reconcile exactly once. |
| X12 | C | Compare SDK, MCP, REST, dashboard and export | Same scoped totals, positions, caveats and ordering |
| X13 | D | Workers contend for the last affordable action | One valid reservation, one effective settlement |
| X14 | D | Rare, systematic, missing and ambiguous content | Correct distinct signal or justified abstention |
| X15 | D | Adaptive and static planners on held-out matters | Pass preregistered effectiveness and safety thresholds. |
| X16 | R | Python and native engines consume the same streams | No unexplained difference in deterministic output. |

**TST-01** [A] Fail continuous integration on an invariant violation. Save minimized counterexamples, input version, seed and expected behavior. Test negative cases directly. Do not accept a passing aggregate percentage as proof of correctness.

**Test T30** Demonstrate that the suite fails if a duplicate earns extra credit, a stale result stays current or an unreadable document disappears from scope. Retain these three mutation tests as release checks.

## 31. Performance and scale

**PER-01** [B] Measure the host with instrumentation disabled, enabled in observation mode and enabled in controlled mode. Break out extraction, serialization, waiting, commit, projection and query time. Include setup and data transfer in end-to-end results. Keep model and network time separately visible.

### Proposed benchmark profiles

| Profile | Dataset and purpose |
| --- | --- |
| Small | 100,000 units, 10,000 obligations and one local writer. Run routinely in continuous integration. |
| Representative | 1 million units, 100,000 applicable questions, one million facts, 10% duplicate attempts and a skewed risk distribution. |
| Stress | 10 million units, one million questions and multiple producers. Measure memory pressure, hot subjects and replay. |
| M&A | 10,000 agreements, 40 clauses each and 241 potential objectives. Compare sparse applicability with 96.4 million potential clause and objective pairs. |

**PER-02** [B] Use a documented baseline machine, provisionally four dedicated CPU cores, 16 GiB RAM and local SSD. Pin runtime, versions, durability, data generator, seed and storage settings. Report cold and warm runs, at least five measured repetitions, p50, p95, p99, sustained throughput, peak RSS and bytes per unit. Include a sustained run and bursts. Keep local and shared results separate.

### Initial engineering targets for the representative local profile

| Operation | Hypothesis for measurement |
| --- | --- |
| Observe a 20-reference return | Added p95 under 2 ms excluding durable commit, reporting queue delay separately |
| Controlled commit of up to 100 observations | p95 under 50 ms including durability |
| Current summary and top 20 gaps | p95 under 100 ms for warm indexed reads |
| Invalidate up to 100 dependent answers | p95 under 250 ms excluding manifest enumeration |
| Restore and replay one million normalized facts | Under 120 seconds and under 2 GiB peak RSS |

**PER-03** [B] Treat these numbers as provisional engineering goals. Establish and ratify budgets after the first reproducible baseline. Report bottlenecks and regressions. Never claim achieved speed or weaken durability to hit a latency target.

**Test T31** Record a baseline, then independently introduce slow storage and a CPU-heavy projection. Profiling must identify the changed component in each case. Save raw measurements and methodology with the build.

## 32. Boundary for a future Rust engine

**RUS-01** [A] Keep Python as the reference implementation and default engine. Specify the engine by ordered inputs, prior state, policy, output deltas and typed errors. Prevent dependencies on database connections, Pydantic internals, Python object identity, host callbacks, system time and network access inside the transition function.

### Narrow computation interface

```text
apply_batch(state, ordered_facts, policy) -> delta, next_position
summarize(state, authorized_query)        -> exact_counters, conditions
rank(state, authorized_query)             -> ordered_gaps, explanations
explain(state, target)                    -> dependency_paths, reason_codes
snapshot(state)                           -> versioned_checkpoint
restore(checkpoint, compatible_policy)    -> state
```

**RUS-02** [B] Specify deterministic ordering, integer bounds, duplicate handling, textual encoding, revision checks and error categories. Separate logical state from engine-local indexes. Rebuild a native cache from portable events if its checkpoint is incompatible. The Python host owns durable commit and authorization. Discard or roll back speculative state on transaction failure.

**RUS-03** [R] Profile first. Consider Rust for large set operations, reverse-edge traversal, sparse indexes, replay and ranking. Test compact arrays or bitmap indexes and batch calls across the language boundary. Compare against indexed SQL and optimized Python. Keep plugins, orchestration, model calls and access control in Python.

**RUS-04** [R] Use a standalone Rust crate plus optional [PyO3 bindings](https://pyo3.rs/main/parallelism) and [Maturin wheels](https://www.maturin.rs/bindings). Avoid calling Python per unit. Bound foreign buffers, validate inputs and translate errors into the public types. An unsupported native build must leave the Python package usable.

**RUS-05** [R] Authorize a switch only after a measured bottleneck, a documented performance or memory win, matching safety checks, randomized differential tests and identical golden outputs. Run shadow comparison before opt-in rollout. Fall back by restoring from a verified, compatible position. Do not repeat external actions.

**Test T32** Feed both backends the same batches in multiple chunk sizes. Compare normalized counters, evidence IDs, stale reasons, error categories, stable gap order and restart positions. Binary checkpoint layouts may differ. Any unexplained semantic difference blocks promotion.

## 33. Implementation sequence

The first engineering milestone is a reproducible example that runs on a laptop. A reviewer should be able to explain the result without reading a trace or crediting an agent's self-report.

| Change | Build and demonstrate | Dependency |
| --- | --- | --- |
| 01 | Typed domain objects, policies, snapshot validation and synthetic example | None |
| 02 | Pure Python transitions, exact counters and simple ranked gaps | 01 |
| 03 | SQLite event store, atomic receipts, manifest export, replay and currentness checks | 02 |
| 04 | Direct API, retrieval and submission decorators, structured result hook and local report | 03 |
| 05 | Run the amendment case and baseline evaluation from a clean wheel | 04, gate A |
| 06 | Provider contracts, streaming, Pydantic AI, error modes, CLI and benchmark suite | 05, gate B |
| 07 | Shared store, access controls, REST and MCP with integration tests | 06 |
| 08 | Live map, human review, export, restore and isolation verification | 07, gate C |
| 09 | Schema mapping, missing-content checks, outliers and feedback validation | 08 |
| 10 | Budgeted planner, held-out comparison and rollout controls | 09, gate D |

**BLD-01** [A] Organize the Python package into `domain`, `engine`, `application`, `stores`, `sdk` and `adapters`. Keep `domain` independent of transports and persistence. Import optional integrations lazily. Enforce import direction in CI. Keep synthetic fixtures and portable contracts independent of the runtime.

**BLD-02** [B] Publish source and wheel build instructions, typed examples, a provider authoring guide, compatibility matrix, migration notes, privacy defaults, evaluation methodology, security reporting route and changelog. Select a license before public distribution. Check package ownership before publishing.

**BLD-03** [B] Version the SDK, persisted events, projection interchange, policy bundle, report and storage schema independently. Reject unsupported combinations explicitly. Test upgrades from the previous supported release. Announce a migration path before removing an interface. Retain rollback artifacts until the recovery test passes.

**Test T33** On a clean checkout, a contributor can install the declared test dependencies, run the worked case offline, add a new fake provider, repeat the regression suite and produce a report without editing engine code.

## 34. Decisions before deployment

These defaults allow engineering to begin. Each can be changed through an explicit versioned decision. Local development needs no client decisions. A production matter needs named owners for the policies it relies on.

| Decision | Proposed starting point | Accountable role |
| --- | --- | --- |
| First host | Synthetic M&A portfolio, then one instrumented Python RAG pipeline and a standalone reference host | Product lead |
| Version of record | Immutable host export with expected-document list and reviewed dependency mapping | Data owner |
| Applicable objectives | Versioned playbook, reviewed applicability rules and a queue for unknowns | Review lead |
| Risk weighting | Positive unit defaults, documented exceptions and approved matter-specific priorities | Approver |
| Sufficient evidence | Current qualifying delivery, required sources, typed result and explicit negative-evidence rules | Review lead |
| External human review | Named attestation with scope, versions and date, displayed separately | Approver |
| Cross-matter learning | Disabled until expressly authorized and tested | Data owner |
| Release audience | Internal report initially, separately authorized export for each external audience | Matter owner |
| Operational profile | Local trusted development first. Apply service controls before shared client use. | Platform owner |
| Performance and quality | Record baselines before fixing thresholds and adopting native acceleration. | Engineering and evaluation leads |

**DECIS-01** [A] Record outcomes that would change architecture, cost, data handling or scoring in versioned decision records with rationale, effective version and impacted tests. Mark provisional thresholds and configurable defaults clearly in user-facing reports.

**DECIS-02** [C] Before a pilot, document approved scopes, identity source, report audience, data handling, retention, access revocation, failure behavior, acceptable false clearances, review staffing, rollback owner and escalation procedure. Use synthetic data for destructive, fault and planted-issue tests.

**DECIS-03** [D] Before unattended work, demonstrate a stop during an active call, a budget conflict, a permission revocation and a late amendment. Record the budget consumed after cancellation and identify all work left unresolved.

**Test T34** A reviewer unfamiliar with the implementation should be able to reproduce a reported percentage, identify its limits, find one remaining material question and explain the evidence needed to close it.

## 35. Traceability to the review epic

The source is *Review coverage and self-directed exploration*, dated 21 December 2026. Each row maps its numbered requirements to this specification. Section numbers also identify the acceptance test with the same number. The companion CSV expands the mapping for every original requirement.

| Epic IDs | Required behavior | Sections | Additional tests |
| --- | --- | --- | --- |
| 1.1, 1.2 | Automatic, server-observed calls and returned references | 03, 06, 12, 15, 16 | X06 |
| 1.3, 1.4 | Integrity, revision identity and replacement | 04, 10, 19 | X05, X09 |
| 1.5 | Truncation, failed and partial operations | 06, 12, 18 | X02, X06 |
| 2.1, 2.2 | Exposure, objective and weighted measures | 06, 07, 08, 09 | X01, X03, X04 |
| 2.3, 2.4 | Explicit denominators and exclusions | 05, 08, 23 | X07 |
| 2.5 | Independent human evidence | 07, 23, 26 | X12 |
| 3.1, 3.2 | Map, filters and drill-down | 20, 23, 24 | X12 |
| 3.3, 3.4 | Live refresh and dated exports | 18, 23, 28 | X11, X12 |
| 4.1, 4.2, 4.3 | Tools, ordering and explanations | 20, 24, 25 | X04, X12 |
| 4.4 | Delegated access | 25, 26, 27 | X10 |
| 5.1, 5.2, 5.3 | Meaning, comparable cohorts and detectors | 07, 22 | X14 |
| 5.4, 5.5, 5.6 | Absence, values and evidence links | 05, 07, 22 | X14 |
| 5.7, 5.8 | Feedback and small cohorts | 22, 27 | X14 |
| 6.1, 6.2 | Broad passes and replanning | 10, 20, 21 | X05, X15 |
| 6.3, 6.4, 6.5, 6.6 | Budgets, reasons, controls and residual work | 16, 21, 25, 34 | X13, X15 |
| 7.1, 7.2, 7.3 | Planted issues, catch rate and miss diagnosis | 09, 29, 30 | X04, X15 |
| 7.4, 7.5 | Regression triggers and live-data separation | 27, 29, 33 | X10, X15 |

### Deliberate refinements

The epic's “read” state becomes boundary-specific delivery. Its highest-state view is a presentation choice over independent facts. Analyzed status requires a current, evidenced answer. Local use can start without MCP. A basic ranked suggestion ships before the adaptive planner.

## 36. Companion contracts and handoff

The document defines the full target. The companion bundle supplies a small portable test case for the first implementation. It can be used before a database, web service or model adapter exists.

| File in the bundle | How to use it |
| --- | --- |
| `requirements.csv` | Filter stable requirement IDs by delivery gate and section acceptance test. |
| `acceptance_tests.csv`, `verification_matrix.csv` | Review the 34 section tests and 16 cross-component checks. |
| `epic_trace.csv` | Check every original epic ID against sections and verification cases. |
| `contracts/projection.schema.json` | Validate the reduced, trusted, ordered inputs used in the amendment example. |
| `fixtures/amendment.json` | Replay the two snapshots, recorded deliveries and versioned assessments. |
| `fixtures/expected.json` | Compare exact ratios, open and blocked questions, current evidence and next work at every prefix. |
| `fixtures/invalid.json` | Exercise structural and semantic rejection paths. |
| `checks/verify.py` | Validate the fixture and compare its independently calculated outputs with the answer key. |

### Contract boundaries

In this fixture a manifest contains complete normalized membership for a tiny matter. A unit alias represents an immutable document revision and canonical region. A question carries its required unit aliases and blockers. A `full` acknowledgment means upstream span checks already succeeded. Partial observations are explicitly listed. Only a qualifying present assessment is exercised.

The test harness receives trusted synthetic facts. It has no authority to authenticate a production caller, attest a real delivery or make a review decision. Full production validation includes the envelope, authorization, idempotency, evidence, storage and integrity controls in sections 04 through 19 and 26 through 28.

### First implementation task

Implement a pure transition function that passes every prefix in the worked case. Add arbitrary batch boundaries, an exact retry and a second scoped copy. Next persist and replay the same events through SQLite. Instrument a real retrieval path only after the stored result agrees with the reference. Keep every accepted counterexample as a permanent regression case.

The companion verifier checks the specification examples only. A passing result gives engineers a reproducible target. A product release still needs its own test, security, recovery and performance evidence.
