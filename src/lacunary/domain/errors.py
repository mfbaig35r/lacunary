"""Typed rejection codes. A rejected batch changes nothing; the code says why."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    SCHEMA = "SCHEMA"
    WRONG_SCOPE = "WRONG_SCOPE"
    EVENT_ID_CONFLICT = "EVENT_ID_CONFLICT"
    SEQUENCE = "SEQUENCE"
    STALE_SNAPSHOT = "STALE_SNAPSHOT"
    RESERVED_SNAPSHOT = "RESERVED_SNAPSHOT"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"
    DUPLICATE_UNIT = "DUPLICATE_UNIT"
    DUPLICATE_QUESTION = "DUPLICATE_QUESTION"
    REUSED_UNIT = "REUSED_UNIT"
    BAD_REVISION = "BAD_REVISION"
    UNKNOWN_UNIT = "UNKNOWN_UNIT"
    UNKNOWN_DOCUMENT = "UNKNOWN_DOCUMENT"
    EXCLUDED_MEMBER = "EXCLUDED_MEMBER"
    INVALID_MANIFEST = "INVALID_MANIFEST"
    UNKNOWN_QUESTION = "UNKNOWN_QUESTION"
    UNSUPPORTED_BOUNDARY = "UNSUPPORTED_BOUNDARY"
    AMBIGUOUS_SPANS = "AMBIGUOUS_SPANS"
    BLOCKED = "BLOCKED"
    DUPLICATE_ASSESSMENT = "DUPLICATE_ASSESSMENT"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    DUPLICATE_CALL = "DUPLICATE_CALL"
    UNKNOWN_CALL = "UNKNOWN_CALL"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    UNAVAILABLE_POSITION = "UNAVAILABLE_POSITION"


class Rejected(ValueError):
    def __init__(self, code: ErrorCode, event_id: str | None, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.event_id = event_id
        self.detail = detail
