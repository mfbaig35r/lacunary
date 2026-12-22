# 0022. Configuration layers, host limits and the command line

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: CFG-02, CFG-03, CFG-04

## Decision

Configuration resolves in five layers: built-in defaults, a TOML file, `LACUNARY_<SECTION>__<KEY>` environment variables, constructor arguments and run overrides. Run overrides may set only capture mode, batch size, step limit and planner mode. Host limits come only from host code (`host=`) or the file's `[host]` section; a file may tighten them but not loosen them, and the environment, arguments and run overrides cannot set them at all. Defaults are brought within the limits; anything a layer sets above a limit is an error naming that layer, never silently lowered. Unknown settings, malformed numbers and durations, negative limits, unsupported combinations and any identity field are refused. Environment names without `__` are not configuration, so tooling variables such as `LACUNARY_HYPOTHESIS_PROFILE` pass untouched.

Each run records a digest of the redacted resolved configuration (no paths or identities) plus the injected components, and a digest of the version manifest. Signing keys come from a host `secrets` provider when one is given, which must return at least 32 bytes; otherwise they are generated once and kept in the store, which suits a single-user local file only.

The `lacunary` command offers `doctor`, `validate`, `replay` and `report` (and `benchmark`, added with the measurement work). Output is JSON on standard output; status 0 means success, 1 means what was checked failed, 2 is a usage error. Commands that read a store never create one, take the scope explicitly, read no further than the last verified position, and write files only to an explicit `--out` path, refusing to replace one without `--overwrite`.

Extras exist only for features that exist: `contracts` (JSON Schema validation) and `pydantic-ai`. Groups for PostgreSQL, service transport, MCP and outlier detection arrive with those features rather than as empty promises.

## Consequences

A host that wants to forbid a setting entirely does so through a limit, not by hiding the setting. A store with no secret provider holds its own keys in the same file as the data it protects.

## Tests

`tests/test_config.py::test_host_limits_bound_every_later_layer`, `tests/test_config.py::test_commands_fail_loudly_and_never_create_stores`, `tests/test_config.py::test_replay_reports_and_fails_on_tampering`, `tests/test_config.py::test_importing_does_no_work`
