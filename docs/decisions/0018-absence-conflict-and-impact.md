# 0018. Absence certificates, conflicts and the impact bound

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: EVD-03, EVD-04, DEP-03, OBS-04, ARC-03, INV-05, DB-02

## Decision

An `absent` answer carries a certificate (expected item, rule revision, examined documents, exceptions). It is accepted only when the inventory is complete, the subject family has no missing member, every examined document is fully parsed and supplied, and every unit of those documents is cited with a full delivery. It counts toward question coverage, not analyzed units, and reopens when an examined document changes.

A second answer to an answered question that agrees (same disposition, conclusion and finding) replaces it quietly and its dependents move over. One that names the current answer in `supersedes` replaces it and reopens its dependents. One that disagrees without naming it puts the question in `conflict`: the earlier answer stops counting, its dependents reopen, later answers join the conflict, and only an adjudication with a rationale chooses a current answer. Waivers stay a separate decision (gate C).

If reopening by traversal would exceed `policy.max_impact`, every remaining current answer reopens with `IMPACT_BOUND` instead of trusting a partial impact set. A delivery the client only claims (`verified: false`) is kept as a claim and never credited. Cache hits record their cache version; an answer-cache hit records no delivery. A manifest with a failed source check is refused, so the previous snapshot stays active. Snapshots may be published as deltas on the active one; unchanged members are shared, not restated.

## Consequences

Equivalence uses the opaque conclusion reference, so hosts that never set one get "agreement" for every re-answer of the same question. Hosts that want conflicts detected must set conclusions.

## Tests

`tests/test_semantics.py::test_t07_absence_needs_the_complete_examined_universe`, `tests/test_semantics.py::test_a_disagreeing_answer_is_a_conflict_until_adjudicated`, `tests/test_semantics.py::test_impact_beyond_the_policy_bound_reopens_everything`, `tests/test_semantics.py::test_worked_case_amendment_as_a_delta_reaches_the_same_state`
