"""Values the host's extractors return and the SDK reports back."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Mode(StrEnum):
    OBSERVE = "observe"  # host behavior wins; capture problems are signaled, never raised
    CONTROLLED = "controlled"  # no session or no durable record means the call fails


@dataclass(frozen=True, slots=True)
class Call:
    """What a receipt extractor sees: the instrumented call's arguments and its response."""

    call_id: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    response: Any


@dataclass(frozen=True, slots=True)
class Handoff:
    """Units the host confirms reached the boundary. `full` units arrived complete in this one
    request; `partial` units were truncated or summarized."""

    full: Sequence[str]
    partial: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class Assessment:
    """A structured answer: which question, and every unit it relied on."""

    question: str
    cites: Sequence[str]
    disposition: str = "present"


@dataclass(frozen=True, slots=True)
class Health:
    """Capture health for one handle. Anything but zeros outside `accepted` and `deduplicated`
    means coverage may be incomplete."""

    accepted: int = 0
    deduplicated: int = 0
    rejected: int = 0
    failed: int = 0
    no_session: int = 0
    unknown_receipts: int = 0
    last_problem: str | None = None
    problems: tuple[str, ...] = field(default=(), repr=False)


class CaptureError(RuntimeError):
    """Controlled mode could not establish a durable record, so the call must not count."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
