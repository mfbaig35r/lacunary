"""Selectors by attribute or key (DEC-03). They read only the named field of each item in a
result; nothing else in the object graph is inspected, and no raw input is kept.

    @review.retrieve(refs=ly.attr("source_ref"))      # [row.source_ref for row in rows]
    @review.retrieve(refs=ly.key("id"))               # [row["id"] for row in rows]
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any


def attr(name: str) -> Callable[[Iterable[Any]], list[str]]:
    def select(items: Iterable[Any]) -> list[str]:
        return [str(getattr(item, name)) for item in items]

    select.__name__ = f"attr({name!r})"
    return select


def key(name: str) -> Callable[[Iterable[Any]], list[str]]:
    def select(items: Iterable[Any]) -> list[str]:
        return [str(item[name]) for item in items]

    select.__name__ = f"key({name!r})"
    return select
