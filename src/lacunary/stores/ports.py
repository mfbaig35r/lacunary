"""Storage ports (EXT-03). The ledger depends on these protocols, not on SQLite.

Contracts every implementation must keep; `lacunary.conformance` checks them:

- Streams are per scope. Sequence numbers are gap-free from 1; `append` refuses any other next
  position. A write context is atomic: everything in it commits or nothing does.
- Accepted records are immutable. Bodies, digests and previous digests are returned exactly as
  appended, in sequence order.
- `command` returns what `save_command` stored for that key in that scope, or None.
- `secret(name)` returns the same bytes for the same name for the life of the store.
- Errors: `Busy` when a writer cannot get the stream in time; nothing else is retryable.
- Timeouts: no call waits longer than the store's configured busy timeout.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager
from typing import Any, Protocol

from lacunary.domain import Fact, Provenance, Scope
from lacunary.stores.sqlite import Checkpoint, CommandRecord, EventRecord, StreamHead


class StreamWriterPort(Protocol):
    def head(self) -> StreamHead: ...

    def command(self, key: str) -> CommandRecord | None: ...

    def events_after(self, seq: int) -> list[EventRecord]: ...

    def append(
        self, facts: list[Fact], command_key: str, at: str, provenance: Provenance
    ) -> str: ...

    def save_command(self, key: str, digest: str, receipt: Any, at: str) -> None: ...

    def bind_policy(self, revision: str) -> str: ...

    def save_projection(self, projection: Any) -> None: ...


class EventStore(Protocol):
    @property
    def owner(self) -> str: ...

    def write(self, scope: Scope) -> AbstractContextManager[StreamWriterPort]: ...

    def head(self, scope: Scope) -> StreamHead: ...

    def events(
        self, scope: Scope, after: int = 0, upto: int | None = None
    ) -> list[EventRecord]: ...

    def rejections(self, scope: Scope) -> list[dict[str, Any]]: ...

    def record_rejection(
        self, scope: Scope, command_key: str, event_id: str | None, code: str, detail: str, at: str
    ) -> None: ...

    def secret(self, name: str) -> bytes: ...

    def save_checkpoint(self, scope: Scope, checkpoint: Checkpoint, at: str) -> None: ...

    def latest_checkpoint(self, scope: Scope, engine: str) -> Checkpoint | None: ...

    def digest_at(self, scope: Scope, seq: int) -> str | None: ...

    def policy(self, scope: Scope) -> str | None: ...

    def close(self) -> None: ...


class BlobStore(Protocol):
    """Content-addressed storage for large immutable inputs such as manifests (the spec's
    SnapshotStore). `put` returns "sha256:<hex>" of the bytes; `get` returns them exactly, or
    None when the blob is absent or damaged."""

    def put(self, data: bytes) -> str: ...

    def get(self, digest: str) -> bytes | None: ...

    def digests(self) -> Iterator[str]: ...
