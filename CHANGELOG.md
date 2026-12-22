# Changelog

## 0.0.1 (unreleased)

Gate B: the embeddable SDK.

- Integrity and versions: RFC 8785 record digests (`lacunary-jcs/1`), append-only events, per-family event versions with translation of known older versions, error categories, `lacunary.versions()`, an engine contract for a native implementation.
- Evidence: absence certificates, explicit supersession, conflicts and adjudication, a bound on invalidation that reopens everything rather than truncate, inventory deltas, unverified client claims, cache provenance.
- Views and access: a deny-by-default authorizer, authorized-subset views, as-of and run-only views, filtered gap pages with signed cursors, rankers with explained scores.
- Ports and providers: typed ports with a conformance suite, an in-memory store, paged inventory staging, export packages with content-addressed blobs, trusted plugins with timeouts, assessment validators.
- Capture: call markers in observe mode, retries as attempts of one logical call, lazy iterator capture, nested and duplicate instrumentation handled, bounded observations, attribute and key selectors, signed context tokens across tasks and processes, run start and end markers, host markers when the store is unavailable, a recorder health report, telemetry with optional trace IDs, a Pydantic AI capability.
- Configuration and commands: layered configuration with host limits, a secrets provider, and `lacunary doctor`, `validate`, `replay`, `report` and `benchmark`.
- Reports: denominator health, exclusions, issue counts, ordering basis, actor filter, labeled evaluation attachments; scorecards record abstentions and rerun triggers.
- Impact bound: when a change's reach exceeds `policy.max_impact`, remaining answers are held and blocked for review instead of all reopening; a reviewer keeps or reopens each with `impact.reviewed` (decision 0026).
- Licensed under Apache-2.0.
- Derived facts: the ledger records `assessment.superseded` and `dependency.changed` after the command that caused them, with the cause, outcome and explanation chain; replay checks them; interchange exports leave them out (decision 0025).
- Performance: per-phase measurement and a benchmark harness. Commits now store the projection position instead of the full projection (decision 0024); existing stores still verify and are converted on their next commit.

Gate A: the executable local slice. Domain, engine, SQLite ledger, SDK, report, worked amendment case and baseline evaluation.
