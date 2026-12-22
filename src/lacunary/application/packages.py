"""Self-contained ledger export packages (CAT-03).

A package is a directory:

    package.json      format, scope, integrity profile, head position and digest, versions
    events.jsonl      one record per line: seq, digest, prev, body (manifests replaced by blob refs)
    blobs/            manifests, content-addressed by SHA-256

Reading a package verifies every blob against its digest, puts each manifest back into its
record, and checks every record digest and the chain before a single fact is applied. A missing
or damaged blob stops reconstruction at the last fully verified position. Evidence is never
rebuilt by querying today's documents: everything comes from the package.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lacunary.domain import ErrorCode, Fact, Rejected, Scope
from lacunary.domain.codec import encode_scope
from lacunary.engine import DEFAULT_POLICY, Policy, ReviewState, apply_batch
from lacunary.stores import GENESIS, DirectoryBlobStore, EventStore, record_digest
from lacunary.stores.files import write_private
from lacunary.stores.records import canonical_bytes, decode_record

FORMAT = "lacunary-package/1"
MANIFEST_TYPES = ("manifest.published", "manifest.revised")


class PackageIncomplete(Rejected):
    """The package cannot be reconstructed past `position`."""

    def __init__(self, position: int, detail: str) -> None:
        super().__init__(ErrorCode.MISSING_INPUT, None, f"{detail}; verified through {position}")
        self.position = position


@dataclass(frozen=True, slots=True)
class Package:
    scope: Scope
    profile: str
    head: int
    head_digest: str
    facts: tuple[Fact, ...]


def export_package(store: EventStore, scope: Scope, directory: Path, info: dict[str, Any]) -> Path:
    """Write a package to `directory`, which must not exist or be empty (CFG-04: explicit paths
    only, nothing overwritten)."""
    if directory.exists() and any(directory.iterdir()):
        raise FileExistsError(f"{directory} is not empty")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    blobs = DirectoryBlobStore(directory / "blobs")
    head = store.head(scope)
    lines = []
    for record in store.events(scope):
        body = json.loads(record.body)
        if body["event_type"] in MANIFEST_TYPES:
            body["payload"] = {"blob": blobs.put(canonical_bytes(head.profile, body["payload"]))}
        lines.append(
            json.dumps(
                {
                    "seq": record.fact.seq,
                    "digest": record.digest,
                    "prev": record.prev_digest,
                    "body": body,
                },
                sort_keys=True,
            )
        )
    write_private(directory / "events.jsonl", "\n".join(lines) + "\n")
    meta = {
        "format": FORMAT,
        "scope": encode_scope(scope),
        "profile": head.profile,
        "head": head.head,
        "head_digest": head.digest,
        **info,
    }
    write_private(directory / "package.json", json.dumps(meta, indent=2) + "\n")
    return directory


def read_package(directory: Path) -> Package:
    """Verify and decode a package. Raises PackageIncomplete at the first record that cannot be
    fully verified."""
    meta = json.loads((directory / "package.json").read_text(encoding="utf-8"))
    if meta.get("format") != FORMAT:
        raise Rejected(ErrorCode.SCHEMA, None, f"not a {FORMAT} package")
    scope, profile = Scope(**meta["scope"]), meta["profile"]
    blobs = DirectoryBlobStore(directory / "blobs")
    facts: list[Fact] = []
    prev, position = GENESIS, 0
    for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        body = row["body"]
        if body["event_type"] in MANIFEST_TYPES:
            data = blobs.get(body["payload"]["blob"])
            if data is None:
                raise PackageIncomplete(position, f"blob for record {row['seq']} is missing")
            body["payload"] = json.loads(data)
        text = canonical_bytes(profile, body).decode()
        if row["seq"] != position + 1 or row["prev"] != prev:
            raise PackageIncomplete(position, f"the chain breaks at {row['seq']}")
        if record_digest(scope, row["seq"], prev, text, profile) != row["digest"]:
            raise PackageIncomplete(position, f"record {row['seq']} does not match its digest")
        facts.append(decode_record(text, row["seq"]))
        prev, position = row["digest"], row["seq"]
    if (position, prev) != (meta["head"], meta["head_digest"]):
        raise PackageIncomplete(position, "the package ends before its declared head")
    return Package(scope, profile, position, prev, tuple(facts))


def replay_package(directory: Path, policy: Policy = DEFAULT_POLICY) -> ReviewState:
    """Reconstruct the state a package records, offline, from the package alone."""
    package = read_package(directory)
    state = ReviewState(scope=package.scope)
    for start in range(0, len(package.facts), policy.max_batch):
        state = apply_batch(state, package.facts[start : start + policy.max_batch], policy).state
    return state
