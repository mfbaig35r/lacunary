# 0016. The fact/1 contract ships with the package; validation is optional

- Status: Accepted
- Effective: 0.0.1 (this change)
- Requirements: EVT-02, CFG-03, GOV-01

## Decision

`src/lacunary/contracts/fact.schema.json` (JSON Schema 2020-12, `$id` `https://lacunary.dev/contracts/fact/1`) defines every stored and exported fact: closed objects, ID patterns, integer ranges, enumerations and no fractional quantities. `lacunary.adapters.contract.validate_record` checks a record against the branch for its own event type, refuses any float, and reports the path and the rule broken without repeating values, because rejection reasons are stored. Parse external JSON with `interchange.loads`, which refuses duplicate keys and non-finite numbers.

Validation needs the optional `contracts` extra (`jsonschema`); without it, calling the validator raises installation guidance and nothing else is affected. Typed facts built in Python do not pass through it.

The projection/1 fixture contract stays at `contracts/` in the repository as the handoff gave it.

## Consequences

The schema is hand-maintained beside the codec. Tests keep them aligned: every fact the engine and SDK produce, and every generated stream, must validate and round-trip.

## Tests

`tests/test_contract.py::test_every_produced_fact_validates`, `tests/test_contract.py::test_malformed_records_are_refused_with_a_path`, `tests/test_contract.py::test_rejection_reasons_never_repeat_record_content`, `tests/test_contract.py::test_missing_jsonschema_gives_install_guidance`
