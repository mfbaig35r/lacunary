"""Paged inventory enumeration with staging (INV-04).

A provider lists the collection in pages against a watermark. Nothing is published until every
page has arrived and the whole set checks out: pages continuous, cursors chained, the watermark
and policy digest unchanged throughout, counts as described, IDs unique, one revision per
document, offsets inside their documents, and every link resolvable. Any failure abandons the
refresh; the previous snapshot stays active, and nothing is inferred deleted from a failed page.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from lacunary.domain import Document, Manifest, Question, Unit


@dataclass(frozen=True, slots=True)
class CollectionDescription:
    """What a provider promises before paging: the watermark, the policy digest and how many
    members to expect. `header` holds the manifest-level fields with no members."""

    watermark: str
    policy_digest: str
    documents: int
    units: int
    questions: int
    header: Manifest


@dataclass(frozen=True, slots=True)
class InventoryPage:
    number: int
    cursor: str | None
    next_cursor: str | None
    watermark: str
    policy_digest: str
    documents: tuple[Document, ...] = ()
    units: tuple[Unit, ...] = ()
    questions: tuple[Question, ...] = ()


class CollectionProvider(Protocol):
    """The spec's collection port for enumeration (section 13). Stable pages: listing the same
    watermark and cursor twice returns the same page."""

    def describe(self) -> CollectionDescription: ...

    def list_page(self, watermark: str, cursor: str | None, limit: int) -> InventoryPage: ...


class StagingError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("inventory refresh abandoned: " + "; ".join(problems))
        self.problems = problems


def stage(provider: CollectionProvider, page_size: int = 500, max_pages: int = 100_000) -> Manifest:
    described = provider.describe()
    documents: dict[str, Document] = {}
    units: dict[str, Unit] = {}
    questions: dict[str, Question] = {}
    problems: list[str] = []
    cursor: str | None = None
    for number in range(1, max_pages + 1):
        page = provider.list_page(described.watermark, cursor, page_size)
        if page.number != number:
            raise StagingError([f"expected page {number}, received page {page.number}"])
        if page.cursor != cursor:
            raise StagingError([f"page {number} does not continue from the previous cursor"])
        if page.watermark != described.watermark:
            raise StagingError([f"the watermark changed during enumeration at page {number}"])
        if page.policy_digest != described.policy_digest:
            raise StagingError([f"the policy digest changed at page {number}"])
        for doc in page.documents:
            seen = documents.get(doc.id)
            if seen is not None:
                kind = "revision" if seen.rev != doc.rev else "ID"
                problems.append(f"document {doc.id} appears twice with a different {kind}")
            documents[doc.id] = doc
        for unit in page.units:
            if unit.ref in units:
                problems.append(f"unit {unit.ref} appears twice")
            units[unit.ref] = unit
        for question in page.questions:
            if question.key in questions:
                problems.append(f"question {question.key} appears twice")
            questions[question.key] = question
        cursor = page.next_cursor
        if cursor is None:
            break
    else:
        raise StagingError([f"enumeration did not finish within {max_pages} pages"])
    expected = (described.documents, described.units, described.questions)
    found = (len(documents), len(units), len(questions))
    if found != expected:
        problems.append(f"counts {found} differ from the described {expected}")
    problems += _links(documents, units, questions)
    if problems:
        raise StagingError(problems)
    return replace(
        described.header,
        documents=tuple(documents.values()),
        units=tuple(units.values()),
        questions=tuple(questions.values()),
    )


def _links(
    documents: dict[str, Document], units: dict[str, Unit], questions: dict[str, Question]
) -> list[str]:
    problems = []
    for unit in units.values():
        doc = documents.get(unit.doc)
        if doc is None or doc.rev != unit.rev:
            problems.append(f"unit {unit.ref} points at {unit.doc}@{unit.rev}, not enumerated")
        elif unit.end is not None and doc.length is not None and unit.end > doc.length:
            problems.append(f"unit {unit.ref} ends past {doc.id}")
    for question in questions.values():
        missing = [r for r in question.requires if r not in units]
        if missing:
            problems.append(f"question {question.key} requires unknown {', '.join(missing)}")
    return problems
