"""Benchmarks (PER-01, PER-02, PER-03, test T31).

Each scenario runs one cold repetition, which is reported apart, then at least five measured
repetitions. Latencies are pooled across measured repetitions and reported as p50, p95 and p99
with the raw samples, so a result can be re-analyzed. Time is broken out by phase (see
`lacunary.domain.phases`): the host function's own time, which stands in for model and network
time, is kept apart from everything Lacunary adds. The data generator is deterministic for a
seed. Durability is never relaxed for a benchmark: stores run with `synchronous=FULL`.

The figures are measurements on the machine that produced them, not budgets: budgets are set
only after a reproducible baseline is ratified (PER-03).
"""

from __future__ import annotations

import json
import os
import platform
import random
import resource
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lacunary as ly
from lacunary.application import Ledger
from lacunary.domain import (
    AssessmentRecorded,
    Citation,
    Completeness,
    DeliveryRecorded,
    Disposition,
    Document,
    Fact,
    Manifest,
    ManifestDelta,
    ManifestPublished,
    ParseState,
    Question,
    RetrievalRecorded,
    Scope,
    Unit,
)
from lacunary.domain.phases import NAMES, Phases, phase
from lacunary.stores import SqliteStore
from lacunary.versions import versions

GENERATOR = "bench-gen/1"
SCOPE = Scope("bench", "synthetic", "portfolio")
BASELINE_MACHINE = "4 dedicated CPU cores, 16 GiB RAM, local SSD (provisional, PER-02)"
SCENARIOS = (
    "observe_20",
    "controlled_100",
    "summary_top20",
    "invalidate_100",
    "sustained",
    "burst",
    "replay",
)


@dataclass(frozen=True)
class Profile:
    name: str
    units: int
    questions: int
    replay_facts: int
    units_per_document: int = 40
    duplicate_basis_points: int = 1000  # share of commands retried with the same key
    seed: int = 20261222
    operations: int = 200  # timed operations per measured repetition
    repetitions: int = 5


PROFILES = {
    "tiny": Profile("tiny", units=2_000, questions=400, replay_facts=2_000, operations=40),
    "small": Profile("small", units=100_000, questions=10_000, replay_facts=100_000),
    "representative": Profile(
        "representative", units=1_000_000, questions=100_000, replay_facts=1_000_000
    ),
}
"""`small` and `representative` follow the specification's profiles; `tiny` exists so the test
suite can exercise every scenario in seconds."""


def manifest(profile: Profile) -> Manifest:
    """Documents of `units_per_document` units; each question requires one to three units of
    one document. Risk weight is heavy-tailed. The first 100 questions all require the first
    unit of document `hot`, so changing it reopens exactly 100 answers."""
    rng = random.Random(profile.seed)
    documents = [
        Document(id=f"d{i}", rev="1", state=ParseState.PARSED)
        for i in range(profile.units // profile.units_per_document)
    ]
    documents.append(Document(id="hot", rev="1", state=ParseState.PARSED))
    units = [
        Unit(ref=f"u{i}", doc=f"d{i // profile.units_per_document}", rev="1")
        for i in range(len(documents[:-1]) * profile.units_per_document)
    ]
    units.append(Unit(ref="hot0", doc="hot", rev="1"))
    questions = []
    for j in range(profile.questions):
        if j < 100:
            requires: tuple[str, ...] = ("hot0",)
        else:
            doc = rng.randrange(len(documents) - 1)
            first = doc * profile.units_per_document
            picks = rng.sample(range(profile.units_per_document), rng.randint(1, 3))
            requires = tuple(f"u{first + p}" for p in sorted(picks))
        weight = min(100, 1 + int(rng.paretovariate(1.2)))
        questions.append(
            Question(
                key=f"q{j}",
                subject=f"s{j}",
                objective=f"o{j % 8}",
                requires=requires,
                blocked_by=(),
                weight=weight,
            )
        )
    return Manifest(
        documents=tuple(documents),
        units=tuple(units),
        questions=tuple(questions),
        completeness=Completeness.COMPLETE,
    )


@dataclass
class Sampled:
    cold_ms: float
    samples_ms: list[float]
    phases_ms: dict[str, float]  # per operation, mean over measured repetitions
    operations: int
    extra: dict[str, Any]

    def summary(self) -> dict[str, Any]:
        ordered = sorted(self.samples_ms)
        return {
            "operations": self.operations,
            "cold_ms": round(self.cold_ms, 3),
            "p50_ms": _percentile(ordered, 50),
            "p95_ms": _percentile(ordered, 95),
            "p99_ms": _percentile(ordered, 99),
            "phases_ms_per_operation": {k: round(v, 4) for k, v in self.phases_ms.items()},
            **self.extra,
            "samples_ms": [round(s, 4) for s in self.samples_ms],
        }


def run(
    profile: Profile,
    *,
    scenarios: Sequence[str] = SCENARIOS,
    work: Path | None = None,
    model_ms: float = 0.0,
    date: str | None = None,
) -> dict[str, Any]:
    """Run the scenarios and return raw measurements with their methodology and environment.
    `model_ms` makes the instrumented host function sleep, standing in for model time."""
    unknown = set(scenarios) - set(SCENARIOS)
    if unknown:
        raise ValueError(f"unknown scenarios: {', '.join(sorted(unknown))}")
    if profile.repetitions < 5:
        raise ValueError("at least five measured repetitions are required (PER-02)")
    started = time.perf_counter()
    with _workdir(work) as directory:
        bench = _Bench(profile, directory, model_ms)
        results: dict[str, Any] = {}
        for name in scenarios:
            results[name] = getattr(bench, name)()
        size = bench.bytes_per_unit()
    return {
        "method": __doc__.strip().split("\n\n")[1].replace("\n", " "),
        "profile": asdict(profile),
        "generator": GENERATOR,
        "model_ms": model_ms,
        "environment": environment(),
        "date": date or datetime.now(UTC).date().isoformat(),
        "results": results,
        "bytes_per_unit": size,
        "peak_rss_bytes": _peak_rss(),
        "wall_seconds": round(time.perf_counter() - started, 3),
    }


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> list[dict[str, Any]]:
    """Per scenario, the phase whose time per operation grew the most, and by how much. This is
    how a regression is attributed to a component (T31)."""
    findings = []
    for name, now in current["results"].items():
        before = baseline["results"].get(name)
        if before is None or "phases_ms_per_operation" not in now:
            continue
        growth = {
            p: now["phases_ms_per_operation"][p] - before["phases_ms_per_operation"][p]
            for p in NAMES
        }
        worst = max(growth, key=lambda p: growth[p])
        findings.append(
            {
                "scenario": name,
                "phase": worst,
                "added_ms_per_operation": round(growth[worst], 4),
                "p95_before_ms": before["p95_ms"],
                "p95_after_ms": now["p95_ms"],
            }
        )
    return findings


def environment() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "memory_bytes": _memory_bytes(),
        "sqlite": sqlite3.sqlite_version,
        "durability": {"synchronous": "FULL", "journal_mode": "wal"},
        "storage": "local file in a temporary directory",
        "baseline_machine": BASELINE_MACHINE,
        "versions": versions(),
    }


class _Bench:
    def __init__(self, profile: Profile, directory: Path, model_ms: float) -> None:
        self.profile = profile
        self.directory = directory
        self.model_s = model_ms / 1000
        self.manifest = manifest(profile)
        self.units = [u.ref for u in self.manifest.units]
        self.counter = 0
        self.cursor = 0

    def _review(self, name: str, mode: str = "observe") -> ly.Review:
        return ly.configure(f"sqlite:///{self.directory / name}.db", mode=mode, ids=self._id)

    def _id(self, kind: str) -> str:
        self.counter += 1
        return f"{kind}-{self.counter}"

    def _next_units(self, n: int) -> list[str]:
        """The next `n` unit refs, cycling through the inventory."""
        picked = [self.units[(self.cursor + i) % len(self.units)] for i in range(n)]
        self.cursor += n
        return picked

    def _published(self, name: str, mode: str = "observe") -> ly.Review:
        review = self._review(name, mode)
        with review.session(SCOPE, actor="bench", run_id=f"setup-{name}") as run:
            run.publish(self.manifest, "S1")
        return review

    def observe_20(self) -> dict[str, Any]:
        """A host retrieval returning 20 references: undecorated, then in observe and controlled
        mode. Added latency is reported with and without the durable commit."""
        out: dict[str, Any] = {}
        refs = self.units[:20]

        def search() -> list[str]:
            if self.model_s:
                time.sleep(self.model_s)
            return refs

        for mode in ("disabled", "observe", "controlled"):
            review = self._published(
                f"observe-{mode}", "observe" if mode == "observe" else "controlled"
            )
            call = search if mode == "disabled" else review.retrieve(refs=lambda r: r)(search)
            with review.session(SCOPE, actor="bench", run_id=f"run-{mode}"):
                measured = self._sample(call)
            review.close()
            out[mode] = measured.summary()
        for mode in ("observe", "controlled"):
            phases = out[mode]["phases_ms_per_operation"]
            out[mode]["added_p95_ms"] = round(out[mode]["p95_ms"] - out["disabled"]["p95_ms"], 4)
            out[mode]["added_excluding_commit_ms"] = round(
                sum(v for k, v in phases.items() if k not in ("host", "commit", "waiting")), 4
            )
        return out

    def controlled_100(self) -> dict[str, Any]:
        """One command of 100 observations, durable on return."""
        review = self._published("controlled-100", "controlled")
        with review.session(SCOPE, actor="bench", run_id="run") as run:

            def commit() -> None:
                run.record(*[run.retrieval([ref]) for ref in self._next_units(100)])

            measured = self._sample(commit)
        review.close()
        return measured.summary()

    def summary_top20(self) -> dict[str, Any]:
        """The current summary and the top 20 gaps on a warm state."""
        review = self._published("summary")
        with review.session(SCOPE, actor="bench", run_id="run") as run:
            run.record_delivery(self.units[: len(self.units) // 2])

            def query() -> None:
                with phase("query"):
                    run.coverage()
                    run.gaps(20)

            measured = self._sample(query)
        review.close()
        return measured.summary()

    def invalidate_100(self) -> dict[str, Any]:
        """Revise the document that 100 current answers depend on and time that revision. A unit
        is bound to one document revision, so the revision replaces the unit and re-points the
        100 questions; manifest enumeration is not timed."""
        review = self._published("invalidate")
        revision = [1]
        dependents = self.manifest.questions[:100]
        with review.session(SCOPE, actor="bench", run_id="run") as run:

            def prepare() -> None:
                hot = f"hot{revision[0] - 1}"
                run.record_delivery([hot])
                for q in dependents:
                    run.record_assessment(q.key, [hot])

            def revise() -> None:
                old, rev = f"hot{revision[0] - 1}", str(revision[0] + 1)
                new = f"hot{revision[0]}"
                revision[0] += 1
                run.revise(
                    ManifestDelta(
                        upsert_documents=(Document(id="hot", rev=rev, state=ParseState.PARSED),),
                        remove_units=(old,),
                        upsert_units=(Unit(ref=new, doc="hot", rev=rev),),
                        upsert_questions=tuple(replace(q, requires=(new,)) for q in dependents),
                    ),
                    f"S{rev}",
                )

            measured = self._sample(revise, prepare=prepare, operations=1, repetitions=20)
            reopened = len(run.coverage().stale)
        review.close()
        if reopened != 100:
            raise AssertionError(f"expected 100 reopened answers, got {reopened}")
        return measured.summary()

    def sustained(self) -> dict[str, Any]:
        """Back-to-back commits of ten observations; throughput in facts per second."""
        review = self._published("sustained")
        with review.session(SCOPE, actor="bench", run_id="run") as run:

            def commit() -> None:
                run.record(*[run.retrieval([ref]) for ref in self._next_units(10)])

            measured = self._sample(commit, operations=self.profile.operations * 5)
        review.close()
        total_s = sum(measured.samples_ms) / 1000
        measured.extra["facts_per_second"] = round(len(measured.samples_ms) * 10 / total_s, 1)
        return measured.summary()

    def burst(self) -> dict[str, Any]:
        """Bursts of 50 single-observation commits separated by idle gaps; latency within bursts."""
        review = self._published("burst")
        with review.session(SCOPE, actor="bench", run_id="run") as run:

            def prepare() -> None:
                time.sleep(0.05)

            def commit() -> None:
                run.record_retrieval(self._next_units(1))

            measured = self._sample(commit, prepare=prepare, operations=50)
        review.close()
        return measured.summary()

    def replay(self) -> dict[str, Any]:
        """Restore a stream of `replay_facts` facts in a fresh process: full replay, then from a
        checkpoint. Peak memory is the child's own."""
        path = self.directory / "replay.db"
        self._write_stream(path)
        full = [_child("full", path) for _ in range(self.profile.repetitions + 1)]
        ledger = Ledger(SqliteStore(path))
        ledger.checkpoint(SCOPE)
        ledger.close()
        restored = [_child("checkpoint", path) for _ in range(self.profile.repetitions + 1)]
        return {
            "facts": full[0]["head"],
            "full_replay": _runs(full),
            "checkpoint_restore": _runs(restored),
        }

    def bytes_per_unit(self) -> float | None:
        path = self.directory / "replay.db"
        if not path.exists():
            return None
        return round(path.stat().st_size / self.profile.units, 1)

    def _write_stream(self, path: Path) -> None:
        """Retrievals, deliveries and answers in commands of 100 facts, with a share of commands
        retried under the same key, as a client would after a timeout."""
        rng = random.Random(self.profile.seed + 1)
        ledger = Ledger(SqliteStore(path))
        facts = _Facts()
        ledger.submit(SCOPE, "publish", [facts.publish(self.manifest)])
        units = [u.ref for u in self.manifest.units]
        questions = self.manifest.questions
        written, command = 1, 0
        while written < self.profile.replay_facts:
            batch: list[Fact] = []
            while len(batch) < min(100, self.profile.replay_facts - written):
                roll = rng.random()
                if roll < 0.6:
                    batch.append(facts.retrieval(rng.sample(units, 5)))
                elif roll < 0.9:
                    batch.append(facts.delivery(rng.sample(units, 3)))
                else:
                    q = rng.choice(questions)
                    delivery = facts.delivery(q.requires)
                    batch += [delivery, facts.answer(q, delivery.event_id)]
            key = f"c{command}"
            ledger.submit(SCOPE, key, batch)
            if rng.randrange(10_000) < self.profile.duplicate_basis_points:
                ledger.submit(SCOPE, key, batch)  # a retry: deduplicated, nothing new written
            written, command = ledger.state(SCOPE).head, command + 1
        ledger.close()

    def _sample(
        self,
        operation: Callable[[], object],
        *,
        prepare: Callable[[], object] | None = None,
        operations: int | None = None,
        repetitions: int | None = None,
    ) -> Sampled:
        count = operations or self.profile.operations
        if prepare:
            prepare()
        started = time.perf_counter()
        operation()
        cold_ms = (time.perf_counter() - started) * 1000
        samples: list[float] = []
        recorder = Phases()
        for _ in range(max(repetitions or 0, self.profile.repetitions)):
            if prepare:
                prepare()
            with recorder.recording():
                for _ in range(count):
                    started = time.perf_counter()
                    operation()
                    samples.append((time.perf_counter() - started) * 1000)
        per_op = {k: v * 1000 / len(samples) for k, v in recorder.snapshot().items()}
        return Sampled(cold_ms, samples, per_op, len(samples), {})


class _Facts:
    """Typed facts for the replay stream, numbered in order."""

    def __init__(self) -> None:
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return f"e{self.n}"

    def publish(self, m: Manifest) -> ManifestPublished:
        return ManifestPublished(event_id=self._id(), scope=SCOPE, snapshot="S1", manifest=m)

    def retrieval(self, refs: Sequence[str]) -> RetrievalRecorded:
        return RetrievalRecorded(event_id=self._id(), scope=SCOPE, snapshot="S1", refs=tuple(refs))

    def delivery(self, refs: Sequence[str]) -> DeliveryRecorded:
        return DeliveryRecorded(
            event_id=self._id(),
            scope=SCOPE,
            snapshot="S1",
            boundary="model",
            full=tuple(refs),
            partial=(),
        )

    def answer(self, q: Question, delivery: str) -> AssessmentRecorded:
        event_id = self._id()
        return AssessmentRecorded(
            event_id=event_id,
            scope=SCOPE,
            snapshot="S1",
            assessment_id=f"a-{event_id}",
            question=q.key,
            disposition=Disposition.PRESENT,
            evidence=tuple(Citation(unit=ref, delivery=delivery) for ref in q.requires),
        )


def _child(kind: str, path: Path) -> dict[str, Any]:
    code = (
        "import json, resource, sys, time\n"
        "from lacunary.application import Ledger\n"
        "from lacunary.stores import SqliteStore\n"
        "from lacunary.bench import SCOPE, _peak_rss\n"
        "started = time.perf_counter()\n"
        "ledger = Ledger(SqliteStore(sys.argv[1]))\n"
        "state = ledger.state(SCOPE)\n"
        "elapsed = time.perf_counter() - started\n"
        "print(json.dumps({'seconds': elapsed, 'head': state.head,\n"
        "    'loaded': ledger.restored_from[SCOPE], 'peak_rss_bytes': _peak_rss()}))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=True
    )
    result: dict[str, Any] = json.loads(out.stdout)
    if kind == "checkpoint" and not result["loaded"].startswith("checkpoint"):
        raise AssertionError(f"expected a checkpoint restore, got {result['loaded']}")
    return result


def _runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    cold, measured = runs[0], runs[1:]
    seconds = sorted(r["seconds"] for r in measured)
    return {
        "cold_seconds": round(cold["seconds"], 4),
        "p50_seconds": round(statistics.median(seconds), 4),
        "max_seconds": round(seconds[-1], 4),
        "peak_rss_bytes": max(r["peak_rss_bytes"] for r in runs),
        "loaded": measured[0]["loaded"],
        "samples_seconds": [round(r["seconds"], 4) for r in measured],
    }


def _percentile(ordered: list[float], pct: int) -> float | None:
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, round(pct / 100 * len(ordered) + 0.5) - 1))
    return round(ordered[index], 4)  # nearest rank


def _peak_rss() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)  # bytes on macOS, KiB on Linux


def _memory_bytes() -> int | None:
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        return None


@contextmanager
def _workdir(work: Path | None) -> Iterator[Path]:
    if work is not None:
        work.mkdir(parents=True, exist_ok=True)
        yield work
        return
    with tempfile.TemporaryDirectory(prefix="lacunary-bench-") as directory:
        yield Path(directory)


def with_repetitions(profile: Profile, repetitions: int) -> Profile:
    return replace(profile, repetitions=repetitions)
