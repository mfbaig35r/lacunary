"""Inventory objects inside one scope: documents, units, questions and the manifest that binds them.

External identifiers are opaque strings. A unit alias names one immutable region of one document
revision; a changed revision gets a new alias (MOD-01, MOD-02).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

UNBOUND = ":unbound"
"""Snapshot marker for activity observed before any inventory is attached (PUR-02). Such facts
count as activity only; they never enter coverage. No published snapshot may use this ID."""


@dataclass(frozen=True, slots=True)
class Scope:
    """Access and ordering boundary. Every lookup, check and reference is partitioned by it."""

    tenant: str
    matter: str
    collection: str


class ParseState(StrEnum):
    PARSED = "parsed"
    UNPARSED = "unparsed"


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    rev: str
    state: ParseState


@dataclass(frozen=True, slots=True)
class Unit:
    """A canonical reviewable region, bound to one document revision."""

    ref: str
    doc: str
    rev: str
    weight: int


@dataclass(frozen=True, slots=True)
class Question:
    """One answerable obligation: an objective asked of a subject, with its evidence needs.

    `requires` lists the unit aliases a qualifying answer must cite. `blocked_by` lists documents
    whose unavailability prevents any answer.
    """

    key: str
    subject: str
    objective: str
    requires: tuple[str, ...]
    blocked_by: tuple[str, ...]
    weight: int

    def same_definition(self, other: Question) -> bool:
        """True when an answer to `other` still answers this one. Weight alone never reopens."""
        return (
            self.subject == other.subject
            and self.objective == other.objective
            and set(self.requires) == set(other.requires)
            and set(self.blocked_by) == set(other.blocked_by)
        )


@dataclass(frozen=True, slots=True)
class Manifest:
    """Complete normalized membership of a snapshot, as published, in the order received."""

    documents: tuple[Document, ...]
    units: tuple[Unit, ...]
    questions: tuple[Question, ...]
