# 0009. Evaluation matches on code and a superset of necessary sources

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (46e0448)
- Requirements: VAL-01, VAL-02, VAL-03

## Decision

The decision unit is one labeled question. A finding matches a planted issue when it is on that question, uses the expected code or an allowed alternative, and cites every necessary source (extra citations allowed). A flag on an issue's question that fails the code or evidence test is pending adjudication; a flag on an unlabeled question is missing a label. Neither counts as a true or false positive. Clearing a planted issue is a false clearance. Each miss takes one cause from the ledger in the order blocked, wrongly excluded, stale, unobserved, partial, delivered but missed.

## Consequences

The scorer is looser than the ledger's citation rule (0001). There is no recorded adjudication yet; pending findings are only listed. The portfolio-v1 corpus is small and constructed by the same author as the reviewers, so its figures show the mechanism, not real performance.

## Tests

`tests/test_evaluation.py`
