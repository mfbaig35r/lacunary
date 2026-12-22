# 0002. Evidence may come from an earlier delivery

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (a4d1f7d)
- Requirements: EVD-01, SDK-02, FIX-01

## Context

The worked case answers K2 at sequence 9 citing U2 through delivery E3, recorded under the retired snapshot S1. The model call that produced the answer did not necessarily see U2 again.

## Decision

A cited unit may be linked to any earlier delivery that carried that immutable unit version in full, in the same scope, including one recorded under a retired snapshot. The SDK links each cited unit to the latest such delivery.

## Rationale

Unit aliases name immutable versions, so a delivery of U2 stays a delivery of the same text. The fixture requires this behavior.

## Consequences

An answer can rely on text its own model call never received. A stricter policy (same call, or same run) can be added as an option without changing stored facts.

## Tests

`tests/test_fixture.py::test_every_prefix_matches_expected`, `tests/test_sdk.py::test_decorated_pipeline_records_exactly_the_fixture`
