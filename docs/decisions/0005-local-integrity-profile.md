# 0005. Local integrity profile `lacunary-local/1`

- Status: Accepted for local use; to be replaced before a shared service
- Effective: 0.0.1 (b76a3be)
- Requirements: RPL-02 (gate B), RPL-03, RPL-04

## Decision

Each event record's digest is SHA-256 over sorted-key, whitespace-free UTF-8 JSON of the profile name, scope, sequence, previous digest and fact. The first record chains to `genesis/1`. `verify()` reports `local` or `failed` with the last verified position.

## Rationale

It detects accidental corruption, omitted segments and replaced projections with the standard library alone.

## Consequences

It is not RFC 8785 canonicalization, and anyone able to write the file can rewrite the log and its digests together. Reports say so. Gate B replaces this with a maintained RFC 8785 implementation; gate C adds externally anchored head receipts.

## Tests

`tests/test_ledger.py::test_verify_detects_tampering`
