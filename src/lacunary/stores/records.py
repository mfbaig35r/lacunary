"""How a fact becomes a stored record: canonical bytes, chained digests and family versions.

Integrity profiles (RPL-02). A stream keeps the profile it was created with, so digests written
earlier always verify:

- `lacunary-jcs/1`, the current profile: RFC 8785 canonical JSON via a maintained implementation
  (`rfc8785`), SHA-256 over the canonical bytes of {profile, scope, seq, prev, fact}.
- `lacunary-local/1`, the first profile: sorted-key compact JSON. Kept for streams written with it.

Event family versions (EVT-04). Each event type is versioned on its own as major.minor. A record
without a version is 1.0. A newer minor of a known major adds only optional fields, so it is read;
a newer major, or a minor beyond what this release knows, stops replay at the last position fully
understood. Known older versions are translated by deterministic adapters before decoding.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from typing import Any

import rfc8785

from lacunary.domain import ErrorCode, Fact, Rejected, Scope
from lacunary.domain.codec import canonical, decode_fact, encode_fact, encode_scope

GENESIS = "genesis/1"
LOCAL_PROFILE = "lacunary-local/1"
JCS_PROFILE = "lacunary-jcs/1"
CURRENT_PROFILE = JCS_PROFILE
PROFILES = (LOCAL_PROFILE, JCS_PROFILE)

FAMILY_VERSIONS: dict[str, tuple[int, int]] = {
    "manifest.published": (1, 0),
    "manifest.revised": (1, 0),
    "adjudication.recorded": (1, 0),
    "retrieval.recorded": (1, 0),
    "selection.recorded": (1, 0),
    "delivery.recorded": (1, 0),
    "assessment.recorded": (1, 0),
    "call.started": (1, 0),
    "call.ended": (1, 0),
    "capture.degraded": (1, 0),
    "capture.reconciled": (1, 0),
    "plan.recorded": (1, 0),
    "inventory.refresh_failed": (1, 0),
    "run.started": (1, 0),
    "run.ended": (1, 0),
    "assessment.superseded": (1, 0),
    "impact.reviewed": (1, 0),
    "dependency.changed": (1, 0),
}
"""The newest version of each event family this release writes and fully understands."""

Translator = Callable[[dict[str, Any]], dict[str, Any]]
ADAPTERS: dict[tuple[str, int, int], Translator] = {}
"""Deterministic translations from a known older (family, major, minor) to the current shape."""


class UnsupportedEvent(Rejected):
    """A stored record this release cannot interpret. Nothing at or after `seq` was applied."""

    def __init__(self, seq: int, event_type: str, version: str) -> None:
        super().__init__(
            ErrorCode.UNSUPPORTED_EVENT,
            None,
            f"{event_type} {version} at {seq} is not understood; replayed through {seq - 1}",
        )
        self.seq = seq
        self.position = seq - 1


def canonical_bytes(profile: str, value: Any) -> bytes:
    if profile == JCS_PROFILE:
        return rfc8785.dumps(value)
    if profile == LOCAL_PROFILE:
        return canonical(value)
    raise ValueError(f"unknown integrity profile {profile}")


def encode_record(fact: Fact, profile: str) -> str:
    """The stored body: the fact plus its family version, in the stream's canonical form."""
    record = encode_fact(fact)
    major, minor = FAMILY_VERSIONS[record["event_type"]]
    record["family_version"] = f"{major}.{minor}"
    return canonical_bytes(profile, record).decode()


def decode_record(body: str, seq: int) -> Fact:
    record: dict[str, Any] = json.loads(body)
    kind = record.get("event_type", "")
    version = record.pop("family_version", "1.0")
    major, minor = (int(part) for part in version.split("."))
    known = FAMILY_VERSIONS.get(kind)
    adapter = ADAPTERS.get((kind, major, minor))
    if adapter is not None:
        record = adapter(record)
    elif known is None or major != known[0] or minor > known[1]:
        raise UnsupportedEvent(seq, kind, version)
    return decode_fact(record)


def record_digest(scope: Scope, seq: int, prev_digest: str, body: str, profile: str) -> str:
    """Digest of one record, chained to its predecessor under the stream's profile."""
    envelope: Mapping[str, Any] = {
        "profile": profile,
        "scope": encode_scope(scope),
        "seq": seq,
        "prev": prev_digest,
        "fact": json.loads(body),
    }
    return hashlib.sha256(canonical_bytes(profile, envelope)).hexdigest()
