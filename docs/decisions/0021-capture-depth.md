# 0021. Call markers in both modes, run markers, tokens and the Pydantic AI adapter

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: SDK-03, DEC-01, DEC-03, DEC-04, MOD-04, TXN-03, OPS-01, OPS-02, PUR-03

## Decision

Observe mode now records call markers too, committed with the call's observations after the call, so failed, abandoned and retried attempts stay visible without slowing dispatch. Each marker carries its call, parent, root, logical call and attempt. When one operation is instrumented twice on a call path, the innermost observation is kept and outer frames record markers only; instrumenting the same function twice wraps it once. Generators are wrapped lazily and record what the caller consumed. Observations beyond `max_items` are cut and a degradation marker says so. Markers draw IDs from their own kind so they never shift answer IDs.

A session writes `run.started` (with redacted configuration and version digests) atomically with its first write, and `run.ended` (complete or error, with pending intents) on exit; reports flag other runs without an end marker. If the ledger cannot take even a degradation marker, the SDK appends a host marker beside the store file and reports capture health as unknown until `reconcile_host_markers` moves them in.

`Session.token()` issues an HMAC-signed, expiring token bound to the scope and run; `Review.attach` continues the session in another task, thread or process, keeping parent and root links, and refuses forged, expired or misplaced tokens.

The Pydantic AI adapter is a capability using `after_model_request`, `after_tool_execute` and `after_run`. It checks delivery against the request as sent (after every other capability), counting exact unit text as full and an opening as partial, and records claims only when the provider may rewrite input invisibly. Supported: `pydantic-ai-slim>=2.83,<3`, the tested range.

Health is reported from in-process counters even when the store is unreadable. Telemetry keeps low-cardinality metrics apart from diagnostics, never carries content, and reads OpenTelemetry trace IDs only when it is installed.

## Consequences

Observe mode writes about three facts per call instead of one. Delivery verification by text needs the host to supply candidate unit texts.

## Tests

`tests/test_sdk_depth.py::test_t12_async_iterators_cancellation_errors_and_isolation`, `tests/test_sdk_depth.py::test_context_tokens_carry_a_session_across_threads`, `tests/test_sdk_depth.py::test_host_markers_catch_what_the_ledger_cannot`, `tests/test_pydantic_ai.py::test_delivery_is_checked_after_other_capabilities_change_the_request`
