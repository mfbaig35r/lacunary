"""Conformance checks for every port (EXT-03). Run them against your own implementation:

    from lacunary.conformance import check_event_store
    check_event_store(lambda: MyStore(...))

Each check raises `ConformanceError` naming the port and the rule broken, and returns None when
the implementation keeps the contract. They use synthetic data only.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from lacunary.application import (
    Action,
    AssessmentValidator,
    Authorizer,
    Clock,
    Ledger,
    PolicyProvider,
    TelemetrySink,
)
from lacunary.domain import (
    AssessmentRecorded,
    Citation,
    Completeness,
    DeliveryRecorded,
    Disposition,
    Document,
    Manifest,
    ManifestPublished,
    ParseState,
    Provenance,
    Question,
    RetrievalRecorded,
    Scope,
    Unit,
)
from lacunary.engine import Ranker, ReviewState, apply_batch, rank
from lacunary.stores import BlobStore, Checkpoint, EventStore

SCOPE = Scope("conformance", "synthetic", "c")
OTHER = Scope("conformance", "synthetic", "other")


class ConformanceError(AssertionError):
    def __init__(self, port: str, rule: str) -> None:
        super().__init__(f"{port}: {rule}")
        self.port = port
        self.rule = rule


def _require(condition: bool, port: str, rule: str) -> None:
    if not condition:
        raise ConformanceError(port, rule)


Sample = ManifestPublished | RetrievalRecorded | DeliveryRecorded | AssessmentRecorded


def sample_facts() -> list[Sample]:
    manifest = Manifest(
        documents=(Document("D1", "a", ParseState.PARSED),),
        units=(Unit("U1", "D1", "a", 2), Unit("U2", "D1", "a", 1)),
        questions=(Question("K1", "F1", "obj", ("U1",), (), 3),),
        completeness=Completeness.COMPLETE,
    )
    header: dict[str, Any] = {"scope": SCOPE, "snapshot": "S1"}
    return [
        ManifestPublished(event_id="M1", manifest=manifest, **header),
        RetrievalRecorded(event_id="R1", refs=("U1", "U2"), **header),
        DeliveryRecorded(event_id="D1", boundary="model", full=("U1",), partial=(), **header),
        AssessmentRecorded(
            event_id="A1",
            assessment_id="A1",
            question="K1",
            disposition=Disposition.PRESENT,
            evidence=(Citation("U1", "D1"),),
            **header,
        ),
    ]


def check_event_store(factory: Callable[[], EventStore]) -> None:
    port = "EventStore"
    store = factory()
    try:
        _require(store.head(SCOPE).head == 0, port, "a new stream starts at position 0")
        ledger = Ledger(store)
        for i, fact in enumerate(sample_facts(), start=1):
            ledger.submit(SCOPE, f"cmd-{i}", [fact])
        _require(store.head(SCOPE).head == 4, port, "the head follows appends")
        first, second = store.events(SCOPE), store.events(SCOPE)
        _require(first == second, port, "records are returned identically every time")
        _require([r.fact.seq for r in first] == [1, 2, 3, 4], port, "records come back in order")
        _require(ledger.verify(SCOPE).level == "local", port, "the digest chain verifies")
        _require(store.events(SCOPE, after=1, upto=3)[0].fact.seq == 2, port, "ranges are exact")
        _require(store.head(OTHER).head == 0, port, "streams are independent per scope")

        try:
            with store.write(SCOPE) as writer:
                writer.append(
                    [replace(sample_facts()[1], event_id="R9", seq=5)],
                    "cmd-x",
                    "now",
                    Provenance(),
                )
                raise RuntimeError("abort")
        except RuntimeError:
            pass
        _require(store.head(SCOPE).head == 4, port, "an aborted write commits nothing")

        with store.write(SCOPE) as writer:
            failed = False
            try:
                writer.append(
                    [replace(sample_facts()[1], event_id="R9", seq=9)], "c", "now", Provenance()
                )
            except ValueError:
                failed = True
            _require(failed, port, "append refuses a position other than head + 1")
            _require(writer.command("cmd-1") is not None, port, "saved commands are found")
            _require(writer.command("missing") is None, port, "unknown commands are None")
            _require(
                writer.bind_policy("p/1") == writer.bind_policy("p/2"), port, "policy binds once"
            )

        _require(store.secret("x") == store.secret("x"), port, "secrets are stable")
        _require(store.secret("x") != store.secret("y"), port, "secrets differ by name")
        _require(store.digest_at(SCOPE, 4) == first[-1].digest, port, "digest_at matches records")
        store.save_checkpoint(SCOPE, Checkpoint(4, "e", first[-1].digest, b"{}"), "now")
        latest = store.latest_checkpoint(SCOPE, "e")
        _require(latest is not None and latest.seq == 4, port, "checkpoints are found again")
        store.record_rejection(SCOPE, "cmd-r", None, "SCHEMA", "bad", "now")
        _require(store.rejections(SCOPE)[-1]["code"] == "SCHEMA", port, "rejections are kept")
    finally:
        store.close()


def check_blob_store(factory: Callable[[], BlobStore]) -> None:
    port = "BlobStore"
    store = factory()
    digest = store.put(b'{"manifest": 1}')
    _require(digest.startswith("sha256:"), port, "digests are sha256:<hex>")
    _require(store.get(digest) == b'{"manifest": 1}', port, "blobs come back exactly")
    _require(store.put(b'{"manifest": 1}') == digest, port, "identical bytes share a digest")
    _require(store.get("sha256:" + "0" * 64) is None, port, "unknown digests are None")
    _require(digest in list(store.digests()), port, "stored digests are listed")


def check_authorizer(authorizer: Authorizer, owner: str) -> None:
    port = "Authorizer"
    for action in Action:
        _require(authorizer.allows(owner, action, SCOPE), port, f"the owner may {action}")
        _require(
            authorizer.allows(owner, action, SCOPE) == authorizer.allows(owner, action, SCOPE),
            port,
            "decisions are deterministic",
        )
    _require(
        not any(authorizer.allows("no-such-principal", a, SCOPE) for a in Action),
        port,
        "unknown principals are denied by default",
    )
    _require(
        isinstance(authorizer.hidden_documents(owner, SCOPE), frozenset),
        port,
        "hidden documents are a frozenset",
    )


def _sample_state() -> ReviewState:
    facts = [replace(f, seq=i) for i, f in enumerate(sample_facts()[:3], start=1)]
    return apply_batch(ReviewState(), facts).state


def check_ranker(ranker: Ranker) -> None:
    port = "Ranker"
    state = _sample_state()
    weights = {k: q.weight for k, q in state.questions.items()}
    first, second = rank(state, ranker), rank(state, ranker)
    _require(first == second, port, "scores are deterministic")
    _require(
        {k: q.weight for k, q in state.questions.items()} == weights, port, "weights untouched"
    )
    for gap in first.actionable:
        _require(gap.score is not None, port, "every gap is scored")
        assert gap.score is not None
        _require(gap.score.ranker == ranker.version, port, "scores name the ranker version")
        _require(bool(gap.score.scale and gap.score.tie_break), port, "scale and tie-break shown")


def check_clock(clock: Clock) -> None:
    now = clock()
    _require(now.tzinfo is not None, "Clock", "times are timezone-aware")
    _require(now.utcoffset() == datetime.timedelta(0), "Clock", "times are in UTC")


def check_policy_provider(provider: PolicyProvider) -> None:
    _require(
        provider.policy(SCOPE) == provider.policy(SCOPE),
        "PolicyProvider",
        "a scope always gets the same policy",
    )


def check_assessment_validator(validator: AssessmentValidator) -> None:
    state = _sample_state()
    answer = sample_facts()[3]
    assert isinstance(answer, AssessmentRecorded)
    fact = replace(answer, seq=4)
    first, second = list(validator.validate(state, fact)), list(validator.validate(state, fact))
    _require(first == second, "AssessmentValidator", "results are deterministic")
    _require(all(isinstance(p, str) for p in first), "AssessmentValidator", "problems are strings")


def check_telemetry_sink(sink: TelemetrySink) -> None:
    sink.metric("lacunary.capture.accepted", 1.0, {"mode": "observe"})
    sink.diagnostic("capture.rejected", {"code": "UNKNOWN_UNIT"})


__all__ = [
    "ConformanceError",
    "check_assessment_validator",
    "check_authorizer",
    "check_blob_store",
    "check_clock",
    "check_event_store",
    "check_policy_provider",
    "check_ranker",
    "check_telemetry_sink",
    "sample_facts",
]
