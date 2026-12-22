"""The local application service: accept a command, assign positions, apply it through the engine
and commit facts, receipt and projection together (ARC-01, EVT-03, TXN-01)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from lacunary.application.projection import position as projected_position
from lacunary.application.projection import projection
from lacunary.domain import ErrorCode, Fact, Provenance, Rejected, Scope
from lacunary.domain.codec import canonical, encode_fact, encode_scope
from lacunary.domain.phases import phase
from lacunary.engine import (
    DEFAULT_POLICY,
    IncompatibleCheckpoint,
    Policy,
    ReviewState,
    apply_batch,
    restore,
    snapshot,
)
from lacunary.engine.checkpoint import ENGINE
from lacunary.stores import (
    GENESIS,
    Checkpoint,
    EventStore,
    StreamWriterPort,
    UnsupportedEvent,
    record_digest,
)

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Receipt:
    """Proof of a committed command. `replayed` marks the stored receipt of an earlier identical
    command; nothing was written again."""

    command_key: str
    accepted: tuple[str, ...]
    deduplicated: tuple[str, ...]
    head: int
    head_digest: str
    replayed: bool = False
    derived: tuple[str, ...] = ()
    """Derived facts the ledger recorded after the command's own: answers superseded and
    answers reopened by what the command changed."""

    def to_json(self) -> dict[str, Any]:
        data = {
            "command_key": self.command_key,
            "accepted": list(self.accepted),
            "deduplicated": list(self.deduplicated),
            "head": self.head,
            "head_digest": self.head_digest,
        }
        return data | ({"derived": list(self.derived)} if self.derived else {})

    @classmethod
    def from_json(cls, data: dict[str, Any], *, replayed: bool) -> Receipt:
        return cls(
            command_key=data["command_key"],
            accepted=tuple(data["accepted"]),
            deduplicated=tuple(data["deduplicated"]),
            head=data["head"],
            head_digest=data["head_digest"],
            replayed=replayed,
            derived=tuple(data.get("derived", ())),
        )


@dataclass(frozen=True, slots=True)
class Verification:
    """Result of a local integrity check. `local` detects accidental corruption only: anyone with
    write access to the file can rewrite the log and its digests together (RPL-03)."""

    level: str  # "local" or "failed"
    position: int
    problems: tuple[str, ...]


class Ledger:
    """One local ledger over a store. Keeps each scope's current state in memory and catches up
    from the store inside every write, so a second writer on the same file is never overwritten."""

    def __init__(
        self,
        store: EventStore,
        clock: Clock = utc_now,
        policy: Policy = DEFAULT_POLICY,
        secrets: Callable[[str], bytes] | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._secrets = secrets
        self.policy = policy
        self._states: dict[Scope, ReviewState] = {}
        self.restored_from: dict[Scope, str] = {}
        """How each scope's state was first loaded: from a checkpoint, or by full replay."""

    def submit(
        self,
        scope: Scope,
        command_key: str,
        facts: Sequence[Fact],
        provenance: Provenance | None = None,
    ) -> Receipt:
        """Commit facts atomically under an idempotency key. A fact with seq 0 is placed at the
        head; a nonzero seq is an expected position and is checked, never reassigned."""
        with phase("commit"):
            return self._submit(scope, command_key, facts, provenance)

    def _submit(
        self,
        scope: Scope,
        command_key: str,
        facts: Sequence[Fact],
        provenance: Provenance | None,
    ) -> Receipt:
        with phase("serialization"):
            digest = _command_digest(scope, facts)
        at = self._clock().isoformat()
        try:
            with self._store.write(scope) as writer:
                bound = writer.bind_policy(self.policy.revision)
                if bound != self.policy.revision:
                    raise Rejected(
                        ErrorCode.POLICY_MISMATCH,
                        None,
                        f"the stream was written under {bound}, not {self.policy.revision}",
                    )
                prior = writer.command(command_key)
                if prior is not None:
                    if prior.digest != digest:
                        raise Rejected(ErrorCode.IDEMPOTENCY_CONFLICT, None, command_key)
                    return Receipt.from_json(prior.receipt, replayed=True)
                with phase("projection"):
                    state = self._catch_up(scope, writer)
                    applied = apply_batch(state, _sequence(state, facts), self.policy, record=True)
                    new = _accepted_facts(applied.state, applied.accepted + applied.derived)
                    projected = projected_position(applied.state)
                head_digest = writer.append(new, command_key, at, provenance or Provenance())
                receipt = Receipt(
                    command_key=command_key,
                    accepted=applied.accepted,
                    deduplicated=applied.deduplicated,
                    head=applied.state.head,
                    head_digest=head_digest,
                    derived=applied.derived,
                )
                writer.save_command(command_key, digest, receipt.to_json(), at)
                writer.save_projection(projected)
        except Rejected as rejected:
            self.reject(scope, command_key, rejected)
            raise
        self._states[scope] = applied.state
        return receipt

    @property
    def store(self) -> EventStore:
        return self._store

    def secret(self, name: str) -> bytes:
        """A signing key: from the host's secret provider when one is given, otherwise generated
        once and kept in the store, which suits a single-user local file only."""
        if self._secrets is not None:
            key = self._secrets(name)
            if len(key) < 32:
                raise ValueError(f"secret {name!r} from the provider is shorter than 32 bytes")
            return key
        return self._store.secret(name)

    @property
    def owner(self) -> str:
        return self._store.owner

    def now(self) -> str:
        return self._clock().isoformat()

    def reject(self, scope: Scope, command_key: str, rejected: Rejected) -> None:
        """Keep the reason for a rejected attempt, including one refused before submission."""
        at = self._clock().isoformat()
        self._store.record_rejection(
            scope, command_key, rejected.event_id, rejected.code, rejected.detail, at
        )

    def close(self) -> None:
        self._store.close()

    def state(self, scope: Scope, as_of: int | None = None) -> ReviewState:
        """Current state, or the state as of a committed position, rebuilt from the ledger alone."""
        head = self._store.head(scope).head
        if as_of is None:
            cached = self._states.get(scope) or self._load(scope)
            if cached.head != head:
                start = cached if cached.head < head else ReviewState(scope=scope)
                tail = self._store.events(scope, after=start.head)
                cached = self._replay(start, [r.fact for r in tail])
            self._states[scope] = cached
            return cached
        if not 0 <= as_of <= head:
            raise Rejected(ErrorCode.UNAVAILABLE_POSITION, None, f"{as_of} is past head {head}")
        facts = [r.fact for r in self._store.events(scope, upto=as_of)]
        return self._replay(ReviewState(scope=scope), facts)

    def checkpoint(self, scope: Scope) -> int:
        """Persist a checkpoint of the current state; returns the position it covers."""
        state = self.state(scope)
        digest = self._store.digest_at(scope, state.head)
        assert digest is not None
        body = snapshot(state, self.policy)
        self._store.save_checkpoint(
            scope, Checkpoint(state.head, ENGINE, digest, body), self._clock().isoformat()
        )
        return state.head

    def _load(self, scope: Scope) -> ReviewState:
        """Cold start: the latest checkpoint whose position still matches the ledger, else a
        full replay. Either way the result is the state the ledger's facts define."""
        saved = self._store.latest_checkpoint(scope, ENGINE)
        if saved is not None:
            try:
                if self._store.digest_at(scope, saved.seq) != saved.head_digest:
                    raise IncompatibleCheckpoint("the ledger at its position has changed")
                state = restore(saved.body, self.policy)
                self.restored_from[scope] = f"checkpoint at {saved.seq}"
                return state
            except IncompatibleCheckpoint as reason:
                self.restored_from[scope] = (
                    f"full replay; checkpoint at {saved.seq} refused: {reason}"
                )
                return ReviewState(scope=scope)
        self.restored_from[scope] = "full replay"
        return ReviewState(scope=scope)

    def _replay(self, state: ReviewState, facts: list[Fact]) -> ReviewState:
        step = self.policy.max_batch
        for start in range(0, len(facts), step):
            state = apply_batch(state, facts[start : start + step], self.policy).state
        return state

    def facts(self, scope: Scope, upto: int | None = None) -> list[Fact]:
        return [r.fact for r in self._store.events(scope, upto=upto)]

    def verify(self, scope: Scope) -> Verification:
        """Check sequence continuity, the digest chain under the stream's integrity profile and the
        stored projection against a full replay. Reports the last position that verified, and
        stops at the first record this release cannot interpret."""
        problems: list[str] = []
        head = self._store.head(scope)
        try:
            records = self._store.events(scope)
        except UnsupportedEvent as unsupported:
            records = self._store.events(scope, upto=unsupported.position)
            problems.append(unsupported.detail)
        prev, position = GENESIS, 0
        for record in records:
            seq = record.fact.seq
            if seq != position + 1:
                problems.insert(0, f"sequence gap before {seq}")
                break
            if record.prev_digest != prev:
                problems.insert(0, f"chain broken at {seq}")
                break
            if record_digest(scope, seq, prev, record.body, head.profile) != record.digest:
                problems.insert(0, f"digest mismatch at {seq}")
                break
            prev, position = record.digest, seq
        if not problems:
            if (head.head, head.digest) != (position, prev):
                problems.append(f"stream head {head.head} does not match the log at {position}")
            else:
                try:
                    problems += self._verify_projections(scope, head.projection)
                except Rejected as refused:  # a well-chained record the engine will not accept
                    problems.append(f"replay refused {refused.event_id}: {refused.detail}")
        return Verification("failed" if problems else "local", position, tuple(problems))

    def _verify_projections(self, scope: Scope, stored: Any) -> list[str]:
        """Replay from nothing and compare: the latest checkpoint's state with the replay at its
        position, then the stored projection position with the replay at the head."""
        problems = []
        facts = self.facts(scope)
        rebuilt = ReviewState(scope=scope)
        saved = self._store.latest_checkpoint(scope, ENGINE)
        if saved is not None and saved.seq <= len(facts):
            rebuilt = self._replay(rebuilt, facts[: saved.seq])
            try:
                restored = restore(saved.body, self.policy)
            except IncompatibleCheckpoint:
                restored = None  # refused on load and replaced by a full replay: not corruption
            if restored is not None and projection(restored) != projection(rebuilt):
                problems.append(f"checkpoint at {saved.seq} differs from replay")
            facts = facts[saved.seq :]
        rebuilt = self._replay(rebuilt, facts)
        # Stores last written before 0.0.1 at 8001e0a hold the full projection; the next commit
        # replaces it with the position.
        expected = projection(rebuilt) if "retrieved" in (stored or {}) else None
        if stored is not None and stored != (expected or projected_position(rebuilt)):
            problems.append(f"stored projection differs from replay at {rebuilt.head}")
        return problems

    def _catch_up(self, scope: Scope, writer: StreamWriterPort) -> ReviewState:
        state = self._states.get(scope, ReviewState(scope=scope))
        head = writer.head().head
        if state.head > head:
            state = ReviewState(scope=scope)
        if state.head < head:
            state = self._replay(state, [r.fact for r in writer.events_after(state.head)])
        return state


def _sequence(state: ReviewState, facts: Sequence[Fact]) -> list[Fact]:
    """Give each unplaced fact its position. A repeated event ID takes its original position, so
    an identical retry deduplicates and a changed one conflicts."""
    head = state.head
    placed: dict[str, Fact] = {}
    out: list[Fact] = []
    for fact in facts:
        prior = placed.get(fact.event_id) or state.seen.get(fact.event_id)
        if fact.seq == 0:
            fact = replace(fact, seq=prior.seq if prior else head + 1)
        if prior is None:
            head = fact.seq
            placed[fact.event_id] = fact
        out.append(fact)
    return out


def _accepted_facts(state: ReviewState, accepted: tuple[str, ...]) -> list[Fact]:
    return [state.seen[event_id] for event_id in accepted]


def _command_digest(scope: Scope, facts: Sequence[Fact]) -> str:
    """Digest of the command as the client sent it, before any server-assigned fields."""
    body = {"scope": encode_scope(scope), "facts": [encode_fact(f) for f in facts]}
    return hashlib.sha256(canonical(body)).hexdigest()
