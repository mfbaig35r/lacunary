"""Application ports (EXT-03). Hosts replace any of these without touching the engine.

Each port states its inputs, outputs, limits, determinism, timeout and errors here; the
conformance checks in `lacunary.conformance` exercise them. Storage ports live in
`lacunary.stores.ports`, `Authorizer` in `lacunary.application.authorization` and `Ranker` in
`lacunary.engine.ranking`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from lacunary.domain import AssessmentRecorded, Gap, Scope
from lacunary.engine import DEFAULT_POLICY, Policy, ReviewState


class Clock(Protocol):
    """Returns the current time, timezone-aware, in UTC. Used only for descriptive timestamps;
    the engine never sees it. Must not block."""

    def __call__(self) -> datetime: ...


class PolicyProvider(Protocol):
    """The policy for a scope. Deterministic: the same scope gets the same policy for the life of
    its stream (a stream refuses a different revision). Must not block."""

    def policy(self, scope: Scope) -> Policy: ...


@dataclass(frozen=True)
class StaticPolicy:
    value: Policy = DEFAULT_POLICY

    def policy(self, scope: Scope) -> Policy:
        return self.value


class AssessmentValidator(Protocol):
    """Host rules an answer must meet before it is recorded, beyond Lacunary's own evidence
    rules. Returns problems as short reason strings without document content; an empty result
    means acceptable. Deterministic for the same state and fact. Bounded by the plugin timeout."""

    def validate(self, state: ReviewState, fact: AssessmentRecorded) -> Sequence[str]: ...


class TelemetrySink(Protocol):
    """Where health signals go (OPS-02). `metric` carries low-cardinality counters only: names
    and attribute values from fixed vocabularies, never IDs or content. `diagnostic` carries
    detail for operators and may hold IDs; it must be kept apart from metrics. Must not raise;
    failures are swallowed by the caller."""

    def metric(self, name: str, value: float, attributes: Mapping[str, str]) -> None: ...

    def diagnostic(self, event: str, detail: Mapping[str, Any]) -> None: ...


class Executor(Protocol):
    """Carries out one recommended operation for a gap, such as fetching exact unit versions and
    delivering them (EXT-02). Optional: without one, Lacunary only recommends. Returns a short
    outcome code. Must be idempotent for the same gap and position, and bounded in time."""

    def execute(self, gap: Gap, position: int) -> str: ...


class Detector(Protocol):
    """Optional background analysis that proposes findings for review (gate D). Pure over the
    state it is given; returns proposals, never facts."""

    def detect(self, state: ReviewState) -> Sequence[Mapping[str, Any]]: ...
