# 0001. A qualifying answer cites exactly its required units

- Status: Provisional, pending evidence from a real host
- Effective: 0.0.1 (b76a3be)
- Requirements: EVD-01, FIX-01, CAT-02

## Context

The reference checker (`checks/verify.py`) accepts an assessment only when the set of cited units equals the question's required set. Retrieval-augmented pipelines routinely cite every passage they were given, including irrelevant ones.

## Decision

The engine accepts an assessment only when its cited units equal the required units, each cited through a delivery that carried it in full. A superset is refused with `INVALID_EVIDENCE`, and the refusal is kept.

## Rationale

It matches the reference checker, so the engine and oracle agree on every generated stream. It also keeps "analyzed" honest: a unit counts as analyzed only because an answer said it relied on it.

## Consequences

An answer that over-cites earns no credit. In the baseline evaluation the static RAG reviewer's one correct finding is refused for this reason. The evaluation scorer uses a looser rule (cites must include every necessary source; see 0009), so a finding can score as correct while the ledger refuses it.

Alternative if this proves too strict: accept a superset, credit only the required units, and record the extras as unqualified citations.

## Tests

`tests/test_fixture.py::test_invalid_case_is_rejected_with_its_code[missing required base]`, `tests/test_sdk.py::test_assessment_without_full_delivery_is_refused_and_kept`, `tests/test_evaluation.py::test_baseline_static_rag`
