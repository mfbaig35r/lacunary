"""SQLite event store: the reference durable backend for one local writer process (DB-01).

Durability settings: write-ahead logging where the filesystem supports it, `synchronous=FULL`,
foreign keys on every connection, explicit `BEGIN IMMEDIATE` write transactions. A new database
file is created readable by its owner only. SQLite does not encrypt it.
"""

from __future__ import annotations

import getpass
import json
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lacunary.domain import Fact, Provenance, Scope
from lacunary.domain.codec import canonical
from lacunary.domain.phases import phase
from lacunary.stores.records import (
    CURRENT_PROFILE,
    GENESIS,
    LOCAL_PROFILE,
    decode_record,
    encode_record,
    record_digest,
)

_SCOPE = "tenant TEXT NOT NULL, matter TEXT NOT NULL, collection TEXT NOT NULL"
_SCOPE_KEY = "tenant, matter, collection"
_WHERE = "tenant = ? AND matter = ? AND collection = ?"
_HEAD = "head, head_digest, projection, integrity"
_MIGRATIONS = (
    f"""
    CREATE TABLE streams (
        {_SCOPE},
        head INTEGER NOT NULL,
        head_digest TEXT NOT NULL,
        projection TEXT,
        PRIMARY KEY ({_SCOPE_KEY})
    );
    CREATE TABLE events (
        {_SCOPE},
        seq INTEGER NOT NULL,
        event_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        body TEXT NOT NULL,
        digest TEXT NOT NULL,
        prev_digest TEXT NOT NULL,
        command_key TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        PRIMARY KEY ({_SCOPE_KEY}, seq),
        UNIQUE ({_SCOPE_KEY}, event_id),
        FOREIGN KEY ({_SCOPE_KEY}) REFERENCES streams ({_SCOPE_KEY})
    );
    CREATE TABLE commands (
        {_SCOPE},
        command_key TEXT NOT NULL,
        digest TEXT NOT NULL,
        receipt TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        PRIMARY KEY ({_SCOPE_KEY}, command_key),
        FOREIGN KEY ({_SCOPE_KEY}) REFERENCES streams ({_SCOPE_KEY})
    );
    CREATE TABLE rejections (
        {_SCOPE},
        id INTEGER PRIMARY KEY,
        command_key TEXT NOT NULL,
        event_id TEXT,
        code TEXT NOT NULL,
        detail TEXT NOT NULL,
        recorded_at TEXT NOT NULL
    );
    CREATE INDEX rejections_by_scope ON rejections ({_SCOPE_KEY}, id);
    """,
    """
    ALTER TABLE events ADD COLUMN actor TEXT;
    ALTER TABLE events ADD COLUMN run_id TEXT;
    ALTER TABLE events ADD COLUMN producer TEXT;
    """,
    f"""
    ALTER TABLE streams ADD COLUMN policy TEXT;
    ALTER TABLE events ADD COLUMN role TEXT;
    CREATE TABLE checkpoints (
        {_SCOPE},
        seq INTEGER NOT NULL,
        engine TEXT NOT NULL,
        head_digest TEXT NOT NULL,
        body BLOB NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY ({_SCOPE_KEY}, seq, engine),
        FOREIGN KEY ({_SCOPE_KEY}) REFERENCES streams ({_SCOPE_KEY})
    );
    CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    f"""
    ALTER TABLE streams ADD COLUMN integrity TEXT;
    UPDATE streams SET integrity = '{LOCAL_PROFILE}';
    CREATE TRIGGER events_are_append_only_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'accepted events are immutable'); END;
    CREATE TRIGGER events_are_append_only_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'accepted events cannot be removed'); END;
    """,
    """
    ALTER TABLE events ADD COLUMN trace_id TEXT;
    ALTER TABLE events ADD COLUMN span_id TEXT;
    """,
)


STORAGE_SCHEMA = len(_MIGRATIONS)


class Busy(RuntimeError):
    """Another writer holds the database. Safe to retry the same command later."""


class UnsupportedSchema(RuntimeError):
    pass


class InsecureStore(PermissionError):
    """The database file is readable or writable by other users (SEC-01)."""


class OwnerMismatch(PermissionError):
    """The store belongs to another owner."""


@dataclass(frozen=True, slots=True)
class Checkpoint:
    seq: int
    engine: str
    head_digest: str
    body: bytes


@dataclass(frozen=True, slots=True)
class EventRecord:
    fact: Fact
    body: str
    digest: str
    prev_digest: str
    command_key: str
    recorded_at: str


@dataclass(frozen=True, slots=True)
class StreamHead:
    head: int
    digest: str
    projection: Any
    profile: str = CURRENT_PROFILE


@dataclass(frozen=True, slots=True)
class CommandRecord:
    digest: str
    receipt: Any


class SqliteStore:
    """A local store has one owner, recorded when it is created. A file other users can read or
    write is refused unless `allow_shared` says the host has protected it some other way."""

    def __init__(
        self,
        path: str | Path,
        *,
        busy_timeout_ms: int = 5000,
        owner: str | None = None,
        allow_shared: bool = False,
    ) -> None:
        if str(path) != ":memory:":
            if not Path(path).exists():
                os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
            mode = Path(path).stat().st_mode
            if mode & 0o077 and not allow_shared:
                raise InsecureStore(
                    f"{path} is accessible to other users (mode {oct(mode & 0o777)}); "
                    "restrict it to its owner, for example with chmod 600"
                )
        self._conn = sqlite3.connect(
            path, isolation_level=None, check_same_thread=False, timeout=busy_timeout_ms / 1000
        )
        self._lock = threading.Lock()
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._migrate()
        self.owner = self._claim(owner or getpass.getuser())

    def _claim(self, owner: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM store_meta WHERE key = 'owner'").fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO store_meta (key, value) VALUES ('owner', ?)", (owner,)
                )
                return owner
        if row[0] != owner:
            raise OwnerMismatch(f"this store belongs to {row[0]}, not {owner}")
        return str(row[0])

    def secret(self, name: str) -> bytes:
        """A per-store random secret, created on first use, for signing cursors and tokens."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM store_meta WHERE key = ?", (f"secret:{name}",)
            ).fetchone()
            if row is None:
                value = os.urandom(32).hex()
                self._conn.execute(
                    "INSERT INTO store_meta (key, value) VALUES (?, ?)", (f"secret:{name}", value)
                )
                return bytes.fromhex(value)
        return bytes.fromhex(row[0])

    def save_checkpoint(self, scope: Scope, checkpoint: Checkpoint, at: str) -> None:
        with self._lock:
            self._conn.execute(
                f"INSERT OR REPLACE INTO checkpoints ({_SCOPE_KEY}, seq, engine, head_digest, body,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *_key(scope),
                    checkpoint.seq,
                    checkpoint.engine,
                    checkpoint.head_digest,
                    checkpoint.body,
                    at,
                ),
            )

    def latest_checkpoint(self, scope: Scope, engine: str) -> Checkpoint | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT seq, head_digest, body FROM checkpoints WHERE {_WHERE} AND engine = ?"
                " ORDER BY seq DESC LIMIT 1",
                (*_key(scope), engine),
            ).fetchone()
        return None if row is None else Checkpoint(row[0], engine, row[1], bytes(row[2]))

    def digest_at(self, scope: Scope, seq: int) -> str | None:
        """The digest of the record at `seq`, or the genesis marker at 0."""
        if seq == 0:
            return GENESIS
        with self._lock:
            row = self._conn.execute(
                f"SELECT digest FROM events WHERE {_WHERE} AND seq = ?", (*_key(scope), seq)
            ).fetchone()
        return None if row is None else str(row[0])

    def policy(self, scope: Scope) -> str | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT policy FROM streams WHERE {_WHERE}", _key(scope)
            ).fetchone()
        return None if row is None else row[0]

    def close(self) -> None:
        self._conn.close()

    def compact(self) -> None:
        """Fold the write-ahead log into the database file and truncate it (a WAL checkpoint).
        Safe at any time; readers keep a consistent view throughout."""
        with self._lock:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def schema_version(self) -> int:
        with self._lock:
            (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        return int(version)

    def journal_mode(self) -> str:
        with self._lock:
            (mode,) = self._conn.execute("PRAGMA journal_mode").fetchone()
        return str(mode)

    @contextmanager
    def write(self, scope: Scope) -> Iterator[StreamWriter]:
        """One atomic write transaction on one scope's stream. Any exception rolls back."""
        with phase("waiting"):
            self._lock.acquire()
        try:
            try:
                with phase("waiting"):
                    self._conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                raise Busy(str(exc)) from exc
            try:
                self._conn.execute(
                    f"INSERT OR IGNORE INTO streams ({_SCOPE_KEY}, head, head_digest, integrity)"
                    " VALUES (?, ?, ?, 0, ?, ?)",
                    (*_key(scope), GENESIS, CURRENT_PROFILE),
                )
                yield StreamWriter(self._conn, scope)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
        finally:
            self._lock.release()

    def head(self, scope: Scope) -> StreamHead:
        with self._lock:
            row = self._conn.execute(
                f"SELECT head, head_digest, projection, integrity FROM streams WHERE {_WHERE}",
                _key(scope),
            ).fetchone()
        return _head(row)

    def events(self, scope: Scope, after: int = 0, upto: int | None = None) -> list[EventRecord]:
        with self._lock:
            return _events(self._conn, scope, after, upto)

    def rejections(self, scope: Scope) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT command_key, event_id, code, detail, recorded_at FROM rejections"
                f" WHERE {_WHERE} ORDER BY id",
                _key(scope),
            ).fetchall()
        keys = ("command_key", "event_id", "code", "detail", "recorded_at")
        return [dict(zip(keys, row, strict=True)) for row in rows]

    def record_rejection(
        self, scope: Scope, command_key: str, event_id: str | None, code: str, detail: str, at: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                f"INSERT INTO rejections ({_SCOPE_KEY}, command_key, event_id, code, detail,"
                " recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*_key(scope), command_key, event_id, code, detail, at),
            )

    def _migrate(self) -> None:
        with self._lock:
            (version,) = self._conn.execute("PRAGMA user_version").fetchone()
            if version > len(_MIGRATIONS):
                raise UnsupportedSchema(f"database schema {version} is newer than this release")
            for target, script in enumerate(_MIGRATIONS[version:], start=version + 1):
                self._conn.executescript(
                    f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {target}; COMMIT;"
                )


class StreamWriter:
    """Operations available inside a write transaction."""

    def __init__(self, conn: sqlite3.Connection, scope: Scope) -> None:
        self._conn, self._scope = conn, scope

    def head(self) -> StreamHead:
        row = self._conn.execute(
            f"SELECT head, head_digest, projection, integrity FROM streams WHERE {_WHERE}",
            _key(self._scope),
        ).fetchone()
        return _head(row)

    def command(self, key: str) -> CommandRecord | None:
        row = self._conn.execute(
            f"SELECT digest, receipt FROM commands WHERE {_WHERE} AND command_key = ?",
            (*_key(self._scope), key),
        ).fetchone()
        return CommandRecord(row[0], json.loads(row[1])) if row else None

    def events_after(self, seq: int) -> list[EventRecord]:
        return _events(self._conn, self._scope, seq, None)

    def append(self, facts: list[Fact], command_key: str, at: str, provenance: Provenance) -> str:
        """Append facts at the head in order and return the new head digest."""
        head = self.head()
        prev, expected = head.digest, head.head
        for fact in facts:
            expected += 1
            if fact.seq != expected:
                raise ValueError(f"append at {fact.seq}, head is {expected - 1}")
            with phase("serialization"):
                body = encode_record(fact, head.profile)
                digest = record_digest(self._scope, fact.seq, prev, body, head.profile)
            self._conn.execute(
                f"INSERT INTO events ({_SCOPE_KEY}, seq, event_id, event_type, body, digest,"
                " prev_digest, command_key, recorded_at, actor, run_id, producer, role,"
                " trace_id, span_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *_key(self._scope),
                    fact.seq,
                    fact.event_id,
                    json.loads(body)["event_type"],
                    body,
                    digest,
                    prev,
                    command_key,
                    at,
                    provenance.actor,
                    provenance.run_id,
                    provenance.producer,
                    provenance.role,
                    provenance.trace_id,
                    provenance.span_id,
                ),
            )
            prev = digest
        self._conn.execute(
            f"UPDATE streams SET head = ?, head_digest = ? WHERE {_WHERE}",
            (expected, prev, *_key(self._scope)),
        )
        return prev

    def save_command(self, key: str, digest: str, receipt: Any, at: str) -> None:
        self._conn.execute(
            f"INSERT INTO commands ({_SCOPE_KEY}, command_key, digest, receipt, recorded_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (*_key(self._scope), key, digest, canonical(receipt).decode(), at),
        )

    def bind_policy(self, revision: str) -> str:
        """Bind the stream to a policy revision on first write; return the bound revision."""
        self._conn.execute(
            f"UPDATE streams SET policy = ? WHERE {_WHERE} AND policy IS NULL",
            (revision, *_key(self._scope)),
        )
        (bound,) = self._conn.execute(
            f"SELECT policy FROM streams WHERE {_WHERE}", _key(self._scope)
        ).fetchone()
        return str(bound)

    def save_projection(self, projection: Any) -> None:
        with phase("serialization"):
            text = canonical(projection).decode()
        self._conn.execute(
            f"UPDATE streams SET projection = ? WHERE {_WHERE}", (text, *_key(self._scope))
        )


def _key(scope: Scope) -> tuple[str, str, str]:
    return scope.tenant, scope.matter, scope.collection


def _head(row: tuple[int, str, str | None, str | None] | None) -> StreamHead:
    if row is None:
        return StreamHead(0, GENESIS, None)
    head, digest, projection, profile = row
    return StreamHead(
        head, digest, json.loads(projection) if projection else None, profile or LOCAL_PROFILE
    )


def _events(
    conn: sqlite3.Connection, scope: Scope, after: int, upto: int | None
) -> list[EventRecord]:
    rows = conn.execute(
        "SELECT seq, body, digest, prev_digest, command_key, recorded_at FROM events"
        f" WHERE {_WHERE} AND seq > ? AND seq <= ? ORDER BY seq",
        (*_key(scope), after, upto if upto is not None else 2**63 - 1),
    ).fetchall()
    return [
        EventRecord(decode_record(body, seq), body, digest, prev, key, at)
        for seq, body, digest, prev, key, at in rows
    ]
