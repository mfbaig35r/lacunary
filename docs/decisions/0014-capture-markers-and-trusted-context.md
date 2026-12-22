# 0014. Degradation markers in observe mode; identity only from the session

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: DEC-02, EVD-01, EVD-02, CAT-01, MCP-03

## Decision

When observe mode carries on without recording something, the SDK also tries to write a `capture.degraded` fact naming the call. Reports lead with the open markers until `Session.reconcile_capture` closes each one as `recovered` or `lost`, with the proof relied on. If the ledger cannot take even the marker, the health counter and callback are the only signal. Unknown receipts and unresolved chunks stay as health signals only: they are expected for opaque hosts and would flood the ledger.

An assessment's actor and role come from the session. The extractor's `Assessment` has no field for them, so extracted model output cannot assert its own identity. Conclusions are opaque references; their text stays with the host. An adverse finding counts as analyzed and is listed separately with remediation open.

## Consequences

Every observe-mode rejection now writes one extra fact, so a misconfigured extractor shows up as a run of markers rather than silently. Reconciliation is manual.

## Tests

`tests/test_catalog.py::test_observe_failure_leaves_a_marker_that_reconciliation_closes`, `tests/test_catalog.py::test_answers_carry_trusted_context_and_revisions`, `tests/test_catalog.py::test_an_adverse_finding_counts_as_analyzed_and_stays_open_for_remediation`
