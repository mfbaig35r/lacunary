# Writing a provider or a port

Lacunary talks to everything outside its engine through small typed protocols. A host plugs in its own implementation, runs the matching check from `lacunary.conformance`, and wires it into `lacunary.configure` or the `Ledger`. Nothing here needs a subclass: a class with the right methods satisfies the protocol, and mypy checks it.

## Collections: getting an inventory in

A collection provider enumerates what is under review in stable pages, so a large collection never has to be held in memory at once.

```python
from lacunary.application.staging import (
    CollectionDescription,
    CollectionProvider,
    InventoryPage,
    stage,
)


class MyCollection:
    def describe(self) -> CollectionDescription: ...
    def list_page(self, watermark: str, cursor: str | None, limit: int) -> InventoryPage: ...


manifest = stage(MyCollection(), page_size=500)  # verified, or StagingError
run.publish(manifest, snapshot="S7")
```

The contract:

- `describe()` promises a watermark, a policy digest and the number of documents, units and questions, plus a `header` manifest with the manifest-level fields (completeness, exclusions, expected documents, families, rules, source checks) and no members.
- `list_page(watermark, cursor, limit)` is stable: the same watermark and cursor return the same page. Every page repeats the watermark and policy digest, numbers itself, and names the next cursor, or `None` on the last page.
- `stage` checks page continuity, cursors, watermark, policy digest, counts, unique IDs, revisions and links between members before it returns a manifest. Publishing is then one atomic command.
- If staging fails, nothing is published, the previous snapshot stays active, and the host can record `inventory.refresh_failed` so reports show a freshness warning. A missing page is never read as a deletion.

`lacunary.providers.LocalExport` is a complete example: an immutable export directory read as a collection, a `ChunkMap` and an exact-version `fetch`.

## Chunk maps: from your chunks to canonical spans

If your index returns its own chunk IDs, give the decorators a `ChunkMap`:

```python
class MyChunks:
    def map_chunks(self, chunk_ids: Sequence[str]) -> ChunkMapping: ...
```

Return the verbatim byte ranges (`Span(document, rev, start, end)`) each chunk covers in the canonical text, and list every chunk you cannot map in `problems` with a reason. Lacunary never guesses: an unmapped chunk is counted and reported, not credited.

## Ports

| Port | Where | Contract | Check |
| --- | --- | --- | --- |
| `EventStore`, `StreamWriterPort` | `lacunary.stores.ports` | One serialized write transaction per scope; gap-free positions; append-only; receipts stored with their command; checkpoints keyed by engine; a store-held secret per name | `check_event_store(factory)` |
| `BlobStore` | `lacunary.stores.ports` | Content-addressed by SHA-256; `put` is idempotent; `get` returns the exact bytes or `None` | `check_blob_store(factory)` |
| `Authorizer` | `lacunary.application.authorization` | Deny by default; `allows(principal, action, scope)` is checked on every operation; `hidden_documents` names what a principal may not see | `check_authorizer(authorizer, owner)` |
| `Clock` | `lacunary.application.ports` | Timezone-aware UTC `datetime` | `check_clock(clock)` |
| `PolicyProvider` | `lacunary.application.ports` | The `Policy` for a scope; the same revision for the life of a stream | `check_policy_provider(provider)` |
| `AssessmentValidator` | `lacunary.application.ports` | Pure: reads state and a proposed answer, returns reasons to refuse (empty to accept); runs before anything is recorded | `check_assessment_validator(validator)` |
| `TelemetrySink` | `lacunary.application.ports` | `metric` takes low-cardinality attributes only; `diagnostic` may carry identifiers; neither may raise into capture | `check_telemetry_sink(sink)` |
| `Ranker` (optional) | `lacunary.engine.ranking` | Deterministic `score(gap, state)` with every contribution, its version and scale; never changes risk weights | `check_ranker(ranker)` |
| `Executor` (optional) | `lacunary.application.ports` | `execute(gap, position)` acts on one gap as of a ledger position and says what it did | |
| `Detector` (optional) | `lacunary.application.ports` | Pure: proposes findings from state; proposals are facts to validate, not facts | |

`lacunary.stores.MemoryStore` passes the event-store checks and is the smallest example of that port.

## Plugins

A plugin is an installed package that exposes an entry point in the `lacunary.plugins` group and describes itself:

```python
from lacunary.application.plugins import PluginInfo


class HouseRanker:
    lacunary_plugin = PluginInfo("house-ranker", "1.2.0", frozenset({"Ranker"}))
    ...
```

Plugins load only by a name the host trusts, typically from local configuration:

```python
from lacunary.application import Plugins

plugins = Plugins(trusted=review.settings.trusted_plugins, timeout=review.settings.plugin_timeout)
ranker = plugins.load("house-ranker")
```

with `[plugins] trusted = ["house-ranker"]` in the config file. `trusted_names(names, source=...)` refuses executable plugin names in configuration from anywhere but a local file. Each call runs in a worker thread with a timeout, and its version and outcome are logged; `Review.health_report(scope, plugins)` counts timeouts and failures. Memory is not bounded and plugins share the host process, so load only code you would run in the host anyway.
