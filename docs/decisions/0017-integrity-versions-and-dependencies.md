# 0017. RFC 8785 digests, versioned event families and one runtime dependency

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: RPL-02, RPL-03, EVT-04, BLD-03, CFG-01, CFG-03, REL-02

## Decision

New streams use the `lacunary-jcs/1` integrity profile: RFC 8785 canonical JSON from the maintained `rfc8785` package (Trail of Bits, pure Python), which becomes the base package's only runtime dependency. Streams created under `lacunary-local/1` keep it, so their digests still verify. Accepted events are append-only at the database: triggers refuse UPDATE and DELETE. An operator who controls the file can drop the triggers; verification still detects the change, and reports say local verification cannot stop deliberate rewriting.

Stored records carry a per-family `family_version` (major.minor, all 1.0 today). Replay stops at a version this release does not understand and reports the last understood position; registered adapters translate known older versions. `lacunary.versions()` lists every independently versioned part.

Pydantic is not a base dependency. CFG-01 asks for Pydantic v2 at API boundaries; the local profile's boundaries are typed dataclasses and a stdlib-validated config, so the base install stays offline-installable beside one small pure-Python package. Pydantic arrives with the Pydantic AI adapter (an optional extra) and the shared service's REST boundary.

## Consequences

An offline install now needs the `rfc8785` wheel available locally; the clean-install check takes it from uv's cache. Changing a family's meaning or required fields needs a new major version and an adapter or migration.

## Tests

`tests/test_integrity.py::test_new_streams_store_rfc8785_bodies`, `tests/test_integrity.py::test_streams_keep_the_profile_they_were_written_with`, `tests/test_integrity.py::test_t15_replay_stops_at_a_future_event_family`, `tests/test_ledger.py::test_accepted_events_cannot_be_edited_or_removed`
