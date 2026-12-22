# 0006. Activity before any inventory uses the `:unbound` marker

- Status: Accepted
- Effective: 0.0.1 (a4d1f7d)
- Requirements: PUR-02

## Decision

Retrievals and deliveries recorded before a snapshot exists carry the snapshot marker `:unbound`, which cannot collide with a real snapshot ID because the colon is outside the ID pattern. They count as activity and distinct observed references only. Unbound deliveries can never be cited. Assessments need a published snapshot. No manifest may use the marker.

## Consequences

Retroactively binding unbound observations to exact versions (the spec's "later audited mapping") is not implemented; such events stay outside coverage permanently.

## Tests

`tests/test_report.py::test_unbound_activity_never_enters_coverage`, `tests/test_report.py::test_unbound_delivery_cannot_be_cited`, `tests/test_sdk.py::test_t01_activity_before_inventory_then_a_gap_then_a_change`
