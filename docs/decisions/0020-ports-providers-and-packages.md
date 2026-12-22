# 0020. Ports with conformance checks, paged staging and verifiable packages

- Status: Accepted
- Effective: 0.0.1 (this change)
- Requirements: EXT-02, EXT-03, EXT-04, INV-04, CAT-03, T03, T16

## Decision

Every replaceable dependency is a typed protocol with a written contract: event store, blob store, policy provider, clock, authorizer, assessment validator, telemetry sink, ranker, and the optional executor and detector. `lacunary.conformance` checks an implementation against its contract and names the rule broken. SQLite and an in-memory store both pass, and generated streams produce identical state, evidence, blockers and gap order in both.

Capabilities are derived from the host's actual wiring, not declared: activity from any decorator, delivery from a receipt extractor, objective coverage from typed answers, percentages from a complete inventory, execution from a configured executor. Without an executor, next actions stay recommendations.

Plugins load only by name from local configuration, must describe themselves, and run each call in a worker thread under a timeout with version and outcome logged. Threads bound time, not memory or crashes; risky plugins belong in their own process behind a port.

Inventory refreshes stage every page and verify continuity, cursors, watermark, policy digest, counts, unique IDs, single revisions and links before publishing atomically. A failed refresh keeps the previous snapshot and records a freshness warning.

Export packages carry the record bodies with manifests moved to SHA-256 blobs. Reading one verifies every blob, digest and chain link before applying anything; a missing blob stops at the last verified position with `MISSING_INPUT`.

## Tests

`tests/test_ports.py::test_event_stores_conform`, `tests/test_ports.py::test_t03_generated_streams_are_identical_in_both_stores`, `tests/test_providers.py::test_a_damaged_page_abandons_the_refresh_and_keeps_the_old_snapshot`, `tests/test_providers.py::test_t16_a_missing_manifest_blob_stops_at_the_last_valid_position`
