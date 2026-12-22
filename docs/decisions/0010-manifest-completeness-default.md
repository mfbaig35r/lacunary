# 0010. A serialized manifest without completeness is complete

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (b133a8e)
- Requirements: INV-02, CAT-02

## Context

The projection/1 fixture contract has no completeness field, and section 36 defines each fixture manifest as complete normalized membership.

## Decision

`decode_manifest` treats a missing `completeness` as `complete`, and `encode_manifest` omits it when complete, so fixtures round-trip byte for byte. Constructing a `Manifest` in Python has no default: the caller must state completeness.

## Consequences

A host that writes its own manifest JSON and forgets the field gets percentages it may not be entitled to. The safer alternative is a new manifest schema version in which the field is required, with projection/1 handled by the interchange adapter alone.

## Tests

`tests/test_inventory.py::test_rich_manifest_round_trips_and_fixture_shape_is_unchanged`, `tests/test_ledger.py::test_export_replays_in_the_reference_checker`
