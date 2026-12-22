"""The local application service: accept a command, assign positions, apply it through the engine
and commit facts, receipt and projection together (ARC-01, EVT-03, TXN-01)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from lacunary.application.projection import projection
from lacunary.domain import ErrorCode, Fact, Provenance, Rejected, Scope
from lacunary.domain.codec import canonical, encode_fact, encode_scope
from lacunary.engine import ReviewState, apply_batch
from lacunary.stores import GENESIS, SqliteStore, StreamWriter, record_digest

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

    def to_json(self) -> dict[str, Any]:
        return {
            "command_key": self.command_key,
            "accepted": list(self.accepted),
            "deduplicated": list(self.deduplicated),
            "head": self.head,
            "head_digest": self.head_digest,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], *, replayed: bool) -> Receipt:
        return cls(
            command_key=data["command_key"],
            accepted=tuple(data["accepted"]),
            deduplicated=tuple(data["deduplicated"]),
            head=data["head"],
            head_digest=data["head_digest"],
            replayed=replayed,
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

    def __init__(self, store: SqliteStore, clock: Clock = utc_now) -> None:
        self._store = store
        self._clock = clock
        self._states: dict[Scope, ReviewState] = {}

    def submit(
        self,
        scope: Scope,
        command_key: str,
        facts: Sequence[Fact],
        provenance: Provenance | None = None,
    ) -> Receipt:
        """Commit facts atomically under an idempotency key. A fact with seq 0 is placed at the
        head; a nonzero seq is an expected position and is checked, never reassigned."""
        digest = _command_digest(scope, facts)
        at = self._clock().isoformat()
        try:
            with self._store.write(scope) as writer:
                prior = writer.command(command_key)
                if prior is not None:
                    if prior.digest != digest:
                        raise Rejected(ErrorCode.IDEMPOTENCY_CONFLICT, None, command_key)
                    return Receipt.from_json(prior.receipt, replayed=True)
                state = self._catch_up(scope, writer)
                applied = apply_batch(state, _sequence(state, facts))
                new = _accepted_facts(applied.state, applied.accepted)
                head_digest = writer.append(new, command_key, at, provenance or Provenance())
                receipt = Receipt(
                    command_key=command_key,
                    accepted=applied.accepted,
                    deduplicated=applied.deduplicated,
                    head=applied.state.head,
                    head_digest=head_digest,
                )
                writer.save_command(command_key, digest, receipt.to_json(), at)
                writer.save_projection(projection(applied.state))
        except Rejected as rejected:
            self.reject(scope, command_key, rejected)
            raise
        self._states[scope] = applied.state
        return receipt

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
            cached = self._states.get(scope, ReviewState(scope=scope))
            if cached.head != head:
                start = cached if cached.head < head else ReviewState(scope=scope)
                tail = self._store.events(scope, after=start.head)
                cached = apply_batch(start, [r.fact for r in tail]).state
                self._states[scope] = cached
            return cached
        if not 0 <= as_of <= head:
            raise Rejected(ErrorCode.UNAVAILABLE_POSITION, None, f"{as_of} is past head {head}")
        facts = [r.fact for r in self._store.events(scope, upto=as_of)]
        return apply_batch(ReviewState(scope=scope), facts).state

    def facts(self, scope: Scope, upto: int | None = None) -> list[Fact]:
        return [r.fact for r in self._store.events(scope, upto=upto)]

    def verify(self, scope: Scope) -> Verification:
        """Check sequence continuity, the digest chain and the stored projection against a full
        replay. Reports the last position that verified."""
        problems: list[str] = []
        prev, position = GENESIS, 0
        for record in self._store.events(scope):
            seq = record.fact.seq
            if seq != position + 1:
                problems.append(f"sequence gap before {seq}")
                break
            if record.prev_digest != prev:
                problems.append(f"chain broken at {seq}")
                break
            if record_digest(scope, seq, prev, record.body) != record.digest:
                problems.append(f"digest mismatch at {seq}")
                break
            prev, position = record.digest, seq
        head = self._store.head(scope)
        if not problems:
            if (head.head, head.digest) != (position, prev):
                problems.append(f"stream head {head.head} does not match the log at {position}")
            else:
                rebuilt = apply_batch(ReviewState(scope=scope), self.facts(scope)).state
                if head.projection is not None and head.projection != projection(rebuilt):
                    problems.append(f"stored projection differs from replay at {position}")
        return Verification("failed" if problems else "local", position, tuple(problems))

    def _catch_up(self, scope: Scope, writer: StreamWriter) -> ReviewState:
        state = self._states.get(scope, ReviewState(scope=scope))
        head = writer.head().head
        if state.head > head:
            state = ReviewState(scope=scope)
        if state.head < head:
            state = apply_batch(state, [r.fact for r in writer.events_after(state.head)]).state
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
