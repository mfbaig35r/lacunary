# 0012. Full delivery from byte spans, merged within one request

- Status: Accepted
- Effective: 0.0.1 (this change)
- Requirements: MOD-02, OBS-01, OBS-02, EXT-01

## Decision

A unit may carry half-open UTF-8 byte offsets into its document revision's canonical text, and the document then records its byte length and SHA-256 digest. Retrievals and deliveries may report verbatim spans. Within one request, overlapping spans for a document merge; a unit is fully delivered only if the merged spans cover every byte of it, and touched units count as partial. Coverage never accumulates across requests. A span on another revision, or outside the document, is rejected. Ranges that touch no unit are counted as unmapped and reported.

Units without offsets keep the projection/1 behavior: the host's own full and partial acknowledgments are trusted, as the fixture contract says upstream span checks already succeeded. A span may not cover a unit the host reported as partial in the same request.

The local export provider holds the text, checks offsets fall on character boundaries, resolves chunks to spans and fetches exact unit versions. Unresolvable chunks (unknown, retired revision, excluded document, no unit) come back with reasons and are counted in capture health; no other revision is substituted.

## Consequences

The ledger holds offsets and digests, never text. Hosts that cannot report spans can still report unit acknowledgments, at the cost of trusting their own coverage check.

## Tests

`tests/test_spans.py::test_overlapping_spans_in_one_request_make_a_full_delivery`, `tests/test_spans.py::test_x02_halves_in_separate_requests_stay_partial`, `tests/test_spans.py::test_chunk_problems_come_back_with_reasons`, `tests/test_spans.py::test_offsets_inside_a_character_are_refused`
