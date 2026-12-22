"""Resolve a manifest delta against the active manifest (DB-02). Pure; unchanged members are the
same objects as before, so snapshots share them instead of copying."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import TypeVar

from lacunary.domain import Manifest, ManifestDelta

T = TypeVar("T")


class DeltaError(ValueError):
    pass


def apply_delta(base: Manifest, delta: ManifestDelta) -> Manifest:
    keep = {
        name: getattr(delta, name)
        for name in (
            "completeness",
            "watermark",
            "exclusions",
            "expected",
            "unenumerated",
            "families",
            "rules",
            "checks",
        )
        if getattr(delta, name) is not None
    }
    return replace(
        base,
        documents=_merge(
            base.documents, delta.remove_documents, delta.upsert_documents, lambda d: d.id
        ),
        units=_merge(base.units, delta.remove_units, delta.upsert_units, lambda u: u.ref),
        questions=_merge(
            base.questions, delta.remove_questions, delta.upsert_questions, lambda q: q.key
        ),
        **keep,
    )


def _merge(
    base: Iterable[T], remove: tuple[str, ...], upsert: tuple[T, ...], ident: Callable[[T], str]
) -> tuple[T, ...]:
    members = {ident(m): m for m in base}
    unknown = [r for r in remove if r not in members]
    if unknown:
        raise DeltaError(f"cannot remove {', '.join(unknown)}: not in the base manifest")
    for gone in remove:
        del members[gone]
    for item in upsert:
        members[ident(item)] = item  # in place if present, appended if new
    return tuple(members.values())
