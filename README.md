# Lacunary

Review coverage for document-review agents. Lacunary records what a review pipeline retrieved, what reached the model in full and which questions have a current, evidenced answer. When a source is replaced it reopens exactly the answers that depended on it, and it ranks what is left into a next action.

It does not issue legal opinions, certify correctness or sign anything off.

## Status

Gate A in progress (see `docs/spec/Lacunary_Technical_Requirements_v1.md`, section 33):

- [x] 01 Typed domain objects and the synthetic example
- [x] 02 Pure Python transitions, exact counters, ranked gaps
- [x] 03 SQLite event store, atomic receipts, replay
- [ ] 04 Direct API, decorators, local report
- [ ] 05 Amendment case from a clean wheel

## Layout

| Path | Contents |
| --- | --- |
| `src/lacunary/domain` | Frozen domain types. No I/O. |
| `src/lacunary/engine` | Deterministic transitions and read-only queries. No clocks, SQL or network. |
| `src/lacunary/stores` | SQLite event store: ordered facts, digest chain, receipts, projection. |
| `src/lacunary/application` | `Ledger`: idempotent commands, positions, atomic commit, as-of reads, verification. |
| `src/lacunary/adapters` | Format translation, starting with the fixture interchange format. |
| `contracts/`, `fixtures/` | The portable contract and worked case. Not used by the runtime. |
| `checks/verify.py` | The handoff's independent reference checker, kept unmodified as a test oracle. |
| `docs/spec/` | Specification, requirement and test CSVs, original handoff notes. |

## Develop

```bash
uv sync
uv run pytest
scripts/gate.sh          # the full local gate on a clean worktree of HEAD
```
