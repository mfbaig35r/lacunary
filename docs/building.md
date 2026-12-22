# Building, compatibility and upgrades

## From source

```bash
git clone <this repository> lacunary && cd lacunary
uv sync                      # Python 3.11 is pinned in .python-version
uv run pytest
scripts/gate.sh              # the full local gate on a clean worktree of HEAD
```

## A wheel

```bash
uv build                     # dist/lacunary-<version>-py3-none-any.whl and an sdist
pip install dist/lacunary-*.whl
pip install "dist/lacunary-*.whl[contracts,pydantic-ai]"   # with the optional extras
lacunary doctor
```

The wheel is pure Python: no compiler, no Rust toolchain, no native extension. `scripts/clean_install.sh` installs the built wheel offline into a fresh environment, runs the worked example and the baseline evaluation from it, and runs `lacunary doctor` against the result.

## Compatibility

| Part | Supported | Tested by the gate |
| --- | --- | --- |
| Python | 3.11 and later | 3.11 and 3.15 |
| Platforms | Any with CPython and SQLite | macOS arm64 |
| SQLite | 3.35 or later | 3.47 |
| `rfc8785` (required) | 0.1.4 to below 0.2 | locked version |
| `jsonschema` (extra `contracts`) | 4.18 to below 5 | locked version |
| `pydantic-ai-slim` (extra `pydantic-ai`) | 2.83 to below 3 | locked version |

Only combinations the gate runs are claimed. Linux and Windows are expected to work and are not yet tested.

## Versions

`lacunary.versions()` lists every independently versioned part: the SDK, each event family (`major.minor`), the fact contract, the interchange format, the storage schema, the integrity profile, checkpoints, policy, report, metrics and scoring. Reports and run markers carry them.

## Upgrading stores

Opening a store migrates its schema forward in one transaction per step; there is no downgrade. Back up first (see `docs/data-handling.md`), then run `lacunary doctor --store ... --scope ...` and `lacunary replay` after the upgrade.

| Change | Effect on existing stores |
| --- | --- |
| Storage schema 1 to 5 | Applied automatically on open: append-only triggers, per-family versions, trace columns. |
| Integrity profile `lacunary-jcs/1` (RFC 8785) | New streams only. Streams written under `lacunary-local/1` keep it and still verify. |
| Stored projection becomes a position (decision 0024) | A stream last written before this change keeps its full projection, which still verifies; its next commit replaces it with the position. |
| Derived facts (decision 0025) | Streams written before them have none and still verify; new commands record them, so positions after a superseding or reopening command include them. |
| Event families | Replay translates known older versions and stops, naming the last understood position, at a version it does not know. |

A removed interface will be announced in the changelog at least one release before it goes.
