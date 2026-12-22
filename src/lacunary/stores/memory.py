"""An in-memory event store with the same contract as SQLite, for tests and short-lived hosts
(T03). Nothing survives the process."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from lacunary.domain import Fact, Provenance, Scope
from lacunary.stores.records import (
    CURRENT_PROFILE,
    GENESIS,
    decode_record,
    encode_record,
    record_digest,
)
from lacunary.stores.sqlite import Checkpoint, CommandRecord, EventRecord, StreamHead


@dataclass
class _Stream:
    head: StreamHead = field(default_factory=lambda: StreamHead(0, GENESIS, None, CURRENT_PROFILE))
    rows: list[tuple[int, str, str, str, str, str]] = field(default_factory=list)
    commands: dict[str, CommandRecord] = field(default_factory=dict)
    policy: str | None = None
    checkpoints: dict[tuple[int, str], Checkpoint] = field(default_factory=dict)

    def clone(self) -> _Stream:
        return _Stream(
            self.head, list(self.rows), dict(self.commands), self.policy, dict(self.checkpoints)
        )


class MemoryStore:
    def __init__(self, owner: str = "local") -> None:
        self._owner = owner
        self._streams: dict[Scope, _Stream] = {}
        self._rejections: dict[Scope, list[dict[str, Any]]] = {}
        self._secrets: dict[str, bytes] = {}
        self._lock = threading.RLock()

    @property
    def owner(self) -> str:
        return self._owner

    @contextmanager
    def write(self, scope: Scope) -> Iterator[_MemoryWriter]:
        """Work on a copy of the stream and swap it in only if the block completes."""
        with self._lock:
            draft = self._streams.get(scope, _Stream()).clone()
            yield _MemoryWriter(scope, draft)
            self._streams[scope] = draft

    def head(self, scope: Scope) -> StreamHead:
        with self._lock:
            return self._streams.get(scope, _Stream()).head

    def events(self, scope: Scope, after: int = 0, upto: int | None = None) -> list[EventRecord]:
        with self._lock:
            rows = self._streams.get(scope, _Stream()).rows
        return _records(rows, after, upto)

    def rejections(self, scope: Scope) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._rejections.get(scope, []))

    def record_rejection(
        self, scope: Scope, command_key: str, event_id: str | None, code: str, detail: str, at: str
    ) -> None:
        with self._lock:
            self._rejections.setdefault(scope, []).append(
                {
                    "command_key": command_key,
                    "event_id": event_id,
                    "code": code,
                    "detail": detail,
                    "recorded_at": at,
                }
            )

    def secret(self, name: str) -> bytes:
        with self._lock:
            return self._secrets.setdefault(name, os.urandom(32))

    def save_checkpoint(self, scope: Scope, checkpoint: Checkpoint, at: str) -> None:
        with self._lock:
            stream = self._streams.setdefault(scope, _Stream())
            stream.checkpoints[(checkpoint.seq, checkpoint.engine)] = checkpoint

    def latest_checkpoint(self, scope: Scope, engine: str) -> Checkpoint | None:
        with self._lock:
            found = [
                c
                for (seq, e), c in self._streams.get(scope, _Stream()).checkpoints.items()
                if e == engine
            ]
        return max(found, key=lambda c: c.seq, default=None)

    def digest_at(self, scope: Scope, seq: int) -> str | None:
        if seq == 0:
            return GENESIS
        with self._lock:
            rows = self._streams.get(scope, _Stream()).rows
        return rows[seq - 1][2] if 0 < seq <= len(rows) else None

    def policy(self, scope: Scope) -> str | None:
        with self._lock:
            return self._streams.get(scope, _Stream()).policy

    def close(self) -> None:
        pass


class _MemoryWriter:
    def __init__(self, scope: Scope, stream: _Stream) -> None:
        self._scope, self._stream = scope, stream

    def head(self) -> StreamHead:
        return self._stream.head

    def command(self, key: str) -> CommandRecord | None:
        return self._stream.commands.get(key)

    def events_after(self, seq: int) -> list[EventRecord]:
        return _records(self._stream.rows, seq, None)

    def append(self, facts: list[Fact], command_key: str, at: str, provenance: Provenance) -> str:
        head = self._stream.head
        prev, expected = head.digest, head.head
        for fact in facts:
            expected += 1
            if fact.seq != expected:
                raise ValueError(f"append at {fact.seq}, head is {expected - 1}")
            body = encode_record(fact, head.profile)
            digest = record_digest(self._scope, fact.seq, prev, body, head.profile)
            self._stream.rows.append((fact.seq, body, digest, prev, command_key, at))
            prev = digest
        self._stream.head = replace(head, head=expected, digest=prev)
        return prev

    def save_command(self, key: str, digest: str, receipt: Any, at: str) -> None:
        self._stream.commands[key] = CommandRecord(digest, receipt)

    def bind_policy(self, revision: str) -> str:
        if self._stream.policy is None:
            self._stream.policy = revision
        return self._stream.policy

    def save_projection(self, projection: Any) -> None:
        self._stream.head = replace(self._stream.head, projection=projection)


def _records(
    rows: list[tuple[int, str, str, str, str, str]], after: int, upto: int | None
) -> list[EventRecord]:
    return [
        EventRecord(decode_record(body, seq), body, digest, prev, key, at)
        for seq, body, digest, prev, key, at in rows
        if seq > after and (upto is None or seq <= upto)
    ]


class MemoryBlobStore:
    def __init__(self) -> None:
        self._blobs: dict[str, bytes] = {}

    def put(self, data: bytes) -> str:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        self._blobs[digest] = data
        return digest

    def get(self, digest: str) -> bytes | None:
        return self._blobs.get(digest)

    def digests(self) -> Iterator[str]:
        return iter(sorted(self._blobs))
