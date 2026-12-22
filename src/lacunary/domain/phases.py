"""Exclusive per-phase timing for measurement (PER-01).

Code marks where work happens with `phase(name)`; nothing is measured unless a `Phases` recorder
is active in the current context, so the cost when idle is one context variable read. Time is
exclusive: entering a nested phase pauses the enclosing one, so phases never double count. A
recorder assumes one thread of work at a time and is meant for benchmarks, not production.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

NAMES = ("host", "extraction", "serialization", "waiting", "projection", "commit", "query")
"""host: the instrumented function itself, model and network time included. extraction:
selectors and receipt extractors. serialization: canonical encoding and digests. waiting: lock
and transaction acquisition. projection: the engine applying facts and building the stored
projection. commit: everything else inside a durable write, including the fsync. query:
summaries, gap lists and reports."""

_active: ContextVar[Phases | None] = ContextVar("lacunary.phases", default=None)


class Phases:
    def __init__(self) -> None:
        self.seconds: defaultdict[str, float] = defaultdict(float)
        self.counts: defaultdict[str, int] = defaultdict(int)
        self._stack: list[tuple[str, float]] = []  # (name, running since)

    @contextmanager
    def recording(self) -> Iterator[Phases]:
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    def _enter(self, name: str) -> None:
        now = perf_counter()
        if self._stack:
            outer, since = self._stack[-1]
            self.seconds[outer] += now - since
        self._stack.append((name, now))
        self.counts[name] += 1

    def _exit(self) -> None:
        now = perf_counter()
        name, since = self._stack.pop()
        self.seconds[name] += now - since
        if self._stack:
            self._stack[-1] = (self._stack[-1][0], now)

    def snapshot(self) -> dict[str, float]:
        return {name: self.seconds.get(name, 0.0) for name in NAMES}


@contextmanager
def phase(name: str) -> Iterator[None]:
    recorder = _active.get()
    if recorder is None:
        yield
        return
    recorder._enter(name)
    try:
        yield
    finally:
        recorder._exit()
