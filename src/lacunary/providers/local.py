"""Local manifest provider: an immutable host export on disk (EXT-01, MOD-02, INV-01).

The export is one JSON file. It carries each document revision's canonical text, its units as
UTF-8 byte offsets into that text, the review questions, and the host's retrieval chunks mapped
to byte ranges. The provider validates it, builds a manifest that pins every text by digest and
length, and answers two questions at review time: which exact spans a set of chunks stands for,
and what an exact unit version says. Anything it cannot resolve comes back with a reason. It
never substitutes another revision.

Text stays here, with the host. Only offsets, lengths and digests reach the ledger.

    {
      "format": "lacunary-export/1",
      "watermark": "host-export-2026-12-21",
      "completeness": "complete",
      "documents": [
        {"id": "D1", "rev": "a", "state": "parsed", "text": "...",
         "text_rev": "t1", "segmentation_rev": "s1",
         "units": [{"ref": "U1", "start": 0, "end": 120, "weight": 2, "locator": "clause 1"}]}
      ],
      "questions": [...],                       # as in a manifest
      "exclusions": [...], "expected": [...], "unenumerated": [...],
      "chunks": {"index_revision": "idx-7",
                 "items": [{"id": "c1", "document": "D1", "rev": "a", "start": 0, "end": 80}]}
    }
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from lacunary.application.staging import CollectionDescription, InventoryPage
from lacunary.domain import ChunkMapping, Manifest, Span
from lacunary.domain.codec import canonical, decode_manifest, encode_manifest

FORMAT = "lacunary-export/1"


class ExportError(ValueError):
    """The export is inconsistent. Every problem found is listed, not just the first."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("invalid export:\n  " + "\n  ".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Fetched:
    texts: Mapping[str, str]
    problems: tuple[tuple[str, str], ...] = ()  # (unit ref, reason)


@dataclass(frozen=True, slots=True)
class _Chunk:
    document: str
    rev: str
    start: int
    end: int


class LocalExport:
    def __init__(self, data: Mapping[str, Any], digest: str) -> None:
        self.digest = digest
        self.index_revision: str | None = data.get("chunks", {}).get("index_revision")
        self._texts: dict[tuple[str, str], bytes] = {}
        self._units: dict[str, tuple[str, str, int, int]] = {}
        self._chunks: dict[str, _Chunk] = {}
        self._excluded = {x["document"] for x in data.get("exclusions", ())}
        problems: list[str] = []
        if data.get("format") != FORMAT:
            problems.append(f"format must be {FORMAT!r}")
        self._manifest = self._build(data, problems)
        self._index_chunks(data, problems)
        if problems:
            raise ExportError(problems)

    @classmethod
    def load(cls, path: str | Path) -> LocalExport:
        raw = Path(path).read_bytes()
        return cls(json.loads(raw), "sha256:" + hashlib.sha256(raw).hexdigest())

    def manifest(self) -> Manifest:
        return self._manifest

    def describe(self) -> CollectionDescription:
        """The CollectionProvider view of this export, for paged staging (INV-04)."""
        m = self._manifest
        header = replace(m, documents=(), units=(), questions=())
        return CollectionDescription(
            watermark=m.watermark or self.digest,
            policy_digest=self._policy_digest(),
            documents=len(m.documents),
            units=len(m.units),
            questions=len(m.questions),
            header=header,
        )

    def list_page(self, watermark: str, cursor: str | None, limit: int) -> InventoryPage:
        """Stable pages: documents with their units, and questions, `limit` of each per page."""
        m = self._manifest
        if watermark != (m.watermark or self.digest):
            raise ValueError(f"watermark {watermark} is not this export's")
        number = 1 if cursor is None else int(cursor) + 1
        start = (number - 1) * limit
        docs = m.documents[start : start + limit]
        doc_ids = {d.id for d in docs}
        more = start + limit < max(len(m.documents), len(m.questions))
        return InventoryPage(
            number=number,
            cursor=cursor,
            next_cursor=str(number) if more else None,
            watermark=watermark,
            policy_digest=self._policy_digest(),
            documents=docs,
            units=tuple(u for u in m.units if u.doc in doc_ids),
            questions=m.questions[start : start + limit],
        )

    def _policy_digest(self) -> str:
        header = encode_manifest(replace(self._manifest, documents=(), units=(), questions=()))
        return hashlib.sha256(canonical(header)).hexdigest()

    def map_chunks(self, chunk_ids: Sequence[str]) -> ChunkMapping:
        spans: list[Span] = []
        problems: list[tuple[str, str]] = []
        current = {d.id: d.rev for d in self._manifest.documents}
        for chunk_id in chunk_ids:
            chunk = self._chunks.get(chunk_id)
            if chunk is None:
                problems.append((chunk_id, f"unknown chunk in index {self.index_revision}"))
            elif current.get(chunk.document) != chunk.rev:
                problems.append(
                    (chunk_id, f"retired revision {chunk.document}@{chunk.rev}; not substituted")
                )
            elif chunk.document in self._excluded:
                problems.append((chunk_id, f"{chunk.document} is excluded from review"))
            else:
                spans.append(Span(chunk.document, chunk.rev, chunk.start, chunk.end))
                if not self._touches_unit(chunk):
                    problems.append((chunk_id, "unmapped: covers no canonical unit"))
        return ChunkMapping(tuple(spans), tuple(problems))

    def fetch(self, refs: Sequence[str]) -> Fetched:
        """The exact text of each unit version, for a targeted read."""
        texts: dict[str, str] = {}
        problems: list[tuple[str, str]] = []
        for ref in refs:
            located = self._units.get(ref)
            if located is None:
                problems.append((ref, "not in this export; no other version is substituted"))
                continue
            doc, rev, start, end = located
            texts[ref] = self._texts[(doc, rev)][start:end].decode("utf-8")
        return Fetched(texts, tuple(problems))

    def _build(self, data: Mapping[str, Any], problems: list[str]) -> Manifest:
        documents: list[dict[str, Any]] = []
        units: list[dict[str, Any]] = []
        for doc in data["documents"]:
            row = {k: doc[k] for k in ("id", "rev", "state") if k in doc}
            row |= {k: doc[k] for k in ("unmapped", "text_rev", "segmentation_rev") if k in doc}
            text = doc.get("text")
            if text is not None:
                body = text.encode("utf-8")
                self._texts[(doc["id"], doc["rev"])] = body
                row |= {"length": len(body), "digest": hashlib.sha256(body).hexdigest()}
            documents.append(row)
            for unit in doc.get("units", ()):
                units.append(self._unit(doc, unit, text, problems))
        manifest = {
            "documents": documents,
            "units": units,
            "questions": data.get("questions", []),
            "completeness": data.get("completeness", "unknown"),
            "watermark": data.get("watermark") or self.digest,
        }
        for key in ("exclusions", "expected", "unenumerated", "families", "rules"):
            if key in data:
                manifest[key] = data[key]
        return decode_manifest(manifest)

    def _unit(
        self,
        doc: Mapping[str, Any],
        unit: Mapping[str, Any],
        text: str | None,
        problems: list[str],
    ) -> dict[str, Any]:
        row = {"ref": unit["ref"], "doc": doc["id"], "rev": doc["rev"], "weight": unit["weight"]}
        row |= {k: unit[k] for k in ("start", "end", "locator") if k in unit}
        if "start" not in unit:
            return row
        start, end = unit["start"], unit["end"]
        if text is None:
            problems.append(f"{unit['ref']} has offsets but {doc['id']} has no text")
            return row
        body = text.encode("utf-8")
        problem = _range_problem(body, start, end)
        if problem:
            problems.append(f"{unit['ref']}: {problem}")
        else:
            self._units[unit["ref"]] = (doc["id"], doc["rev"], start, end)
        return row

    def _index_chunks(self, data: Mapping[str, Any], problems: list[str]) -> None:
        for item in data.get("chunks", {}).get("items", ()):
            chunk = _Chunk(item["document"], item["rev"], item["start"], item["end"])
            body = self._texts.get((chunk.document, chunk.rev))
            # Chunks of retired revisions stay indexed so they can be refused with a reason.
            if body is not None:
                problem = _range_problem(body, chunk.start, chunk.end)
                if problem:
                    problems.append(f"chunk {item['id']}: {problem}")
                    continue
            if item["id"] in self._chunks:
                problems.append(f"chunk {item['id']} appears twice")
            self._chunks[item["id"]] = chunk

    def _touches_unit(self, chunk: _Chunk) -> bool:
        return any(
            doc == chunk.document and rev == chunk.rev and start < chunk.end and chunk.start < end
            for doc, rev, start, end in self._units.values()
        )


def _range_problem(body: bytes, start: int, end: int) -> str | None:
    """Offsets must form a nonempty half-open range on UTF-8 character boundaries."""
    if not 0 <= start < end <= len(body):
        return f"[{start}, {end}) is outside a text of {len(body)} bytes"
    for offset in (start, end):
        if offset < len(body) and body[offset] & 0xC0 == 0x80:
            return f"offset {offset} falls inside a UTF-8 character"
    return None
