# Lacunary engineering handoff

Version 1.0, 21 December 2026

Start with `Lacunary_Technical_Requirements_v1.md`. It is the editable specification. The corresponding PDF is the reading copy. Section 09 defines the first reproducible case, section 32 defines the optional Rust boundary and section 33 gives the implementation sequence.

The first milestone is an embedded Python review with a local SQLite ledger. Use a typed, deterministic Python engine that accepts batches of facts. Keep network, storage and model adapters outside it. A future Rust implementation must satisfy the same contract.

## What is included

- `requirements.csv` lists the 130 requirements, their first delivery gates and section tests. Read each requirement together with its section's tables and rules.
- `acceptance_tests.csv` contains the 34 section-level scenarios. `verification_matrix.csv` adds 16 cross-component checks.
- `epic_trace.csv` maps all 37 source requirements to sections and tests.
- `contracts/projection.schema.json` describes one trusted fixture event in JSON Schema Draft 2020-12. Validate each array item against it.
- `fixtures/amendment.json` contains ordered normalized input. `fixtures/expected.json` contains the expected current state after each accepted event. Count and weight pairs use numerator first and denominator second. The `questions` field denotes current answered obligations.
- `fixtures/invalid.json` supplies mutations. Each case takes the first `prefix` events, then appends `mutated_event`. The verifier must emit the given error.
- `checks/verify.py` is a focused synthetic-data checker. It covers this one test profile, with present assessments and prevalidated delivery receipts. It has no production authentication, durable storage or model integration.

## Run the example checks

Use Python 3.11 or later in an isolated environment. From the extracted folder, run the following commands. The first installs the verifier's only direct dependency and may need a package index. Once it is installed the verifier runs offline.

```bash
python -m pip install -r checks/requirements.txt
python checks/verify.py
```

A passing check prints `PASS: 9 prefixes, 9 exact retries, 15 invalid cases.`

## First implementation exercise

1. Reimplement the engine from the specification using the fixture input. Do not read the expected file in the engine. Keep it in the test suite.
2. Compare the actual output to every expected prefix. Confirm that the old amendment cannot satisfy the revised question and that direct delivery does not create a retrieval event.
3. Replay through SQLite and compare results across restart, batch sizes and duplicate submissions. Add property-based cases for arbitrary inputs and fault injection.
4. Attach the decorators to a small application, then compare the resulting projection with direct recording. Measure instrumentation overhead separately from model calls.

This handoff contains a requirements baseline and synthetic validation material. The example checks do not demonstrate production readiness, measured performance or a deployed system.
