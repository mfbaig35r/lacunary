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
    INVALID_SPAN = "INVALID_SPAN"
    UNKNOWN_QUESTION = "UNKNOWN_QUESTION"
    UNSUPPORTED_BOUNDARY = "UNSUPPORTED_BOUNDARY"
    AMBIGUOUS_SPANS = "AMBIGUOUS_SPANS"
    BLOCKED = "BLOCKED"
    DUPLICATE_ASSESSMENT = "DUPLICATE_ASSESSMENT"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    STALE_UPSTREAM = "STALE_UPSTREAM"
    DUPLICATE_CALL = "DUPLICATE_CALL"
    UNKNOWN_DEGRADATION = "UNKNOWN_DEGRADATION"
    BATCH_TOO_LARGE = "BATCH_TOO_LARGE"
    POLICY_MISMATCH = "POLICY_MISMATCH"
    UNSUPPORTED_EVENT = "UNSUPPORTED_EVENT"
    CHECKS_FAILED = "CHECKS_FAILED"
    UNKNOWN_ASSESSMENT = "UNKNOWN_ASSESSMENT"
    NO_CONFLICT = "NO_CONFLICT"
    INVALID_CURSOR = "INVALID_CURSOR"
    STALE_CURSOR = "STALE_CURSOR"
    MISSING_INPUT = "MISSING_INPUT"
    UNKNOWN_RUN = "UNKNOWN_RUN"
    DERIVED_FACT = "DERIVED_FACT"  # a client submitted a fact only the ledger may write
    DERIVED_MISMATCH = "DERIVED_MISMATCH"  # a derived fact the engine does not derive
    NO_IMPACT_HOLD = "NO_IMPACT_HOLD"  # no answers are held for review under that cause
    INCOMPLETE_REVIEW = "INCOMPLETE_REVIEW"  # an impact review must place every held answer once
    UNKNOWN_CALL = "UNKNOWN_CALL"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    UNAVAILABLE_POSITION = "UNAVAILABLE_POSITION"


class ErrorCategory(StrEnum):
    """Every rejection falls in exactly one category, so a native engine can promise the same
    categories without matching message text (RUS-02)."""

    INPUT = "input"  # the fact or command is malformed
    STREAM = "stream"  # ordering, identity, idempotency, policy or batch bounds
    REFERENCE = "reference"  # names something unknown, retired, excluded or reused
    EVIDENCE = "evidence"  # the evidence does not qualify
    STATE = "state"  # valid, but not against the current snapshot or position


CATEGORIES: dict[ErrorCode, ErrorCategory] = {
    ErrorCode.SCHEMA: ErrorCategory.INPUT,
    ErrorCode.INVALID_MANIFEST: ErrorCategory.INPUT,
    ErrorCode.INVALID_SPAN: ErrorCategory.INPUT,
    ErrorCode.DUPLICATE_DOCUMENT: ErrorCategory.INPUT,
    ErrorCode.DUPLICATE_UNIT: ErrorCategory.INPUT,
    ErrorCode.DUPLICATE_QUESTION: ErrorCategory.INPUT,
    ErrorCode.UNSUPPORTED_EVENT: ErrorCategory.INPUT,
    ErrorCode.WRONG_SCOPE: ErrorCategory.STREAM,
    ErrorCode.EVENT_ID_CONFLICT: ErrorCategory.STREAM,
    ErrorCode.SEQUENCE: ErrorCategory.STREAM,
    ErrorCode.IDEMPOTENCY_CONFLICT: ErrorCategory.STREAM,
    ErrorCode.POLICY_MISMATCH: ErrorCategory.STREAM,
    ErrorCode.BATCH_TOO_LARGE: ErrorCategory.STREAM,
    ErrorCode.DUPLICATE_ASSESSMENT: ErrorCategory.STREAM,
    ErrorCode.DUPLICATE_CALL: ErrorCategory.STREAM,
    ErrorCode.REUSED_UNIT: ErrorCategory.REFERENCE,
    ErrorCode.BAD_REVISION: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_UNIT: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_DOCUMENT: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_QUESTION: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_CALL: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_DEGRADATION: ErrorCategory.REFERENCE,
    ErrorCode.EXCLUDED_MEMBER: ErrorCategory.REFERENCE,
    ErrorCode.INVALID_EVIDENCE: ErrorCategory.EVIDENCE,
    ErrorCode.AMBIGUOUS_SPANS: ErrorCategory.EVIDENCE,
    ErrorCode.UNSUPPORTED_BOUNDARY: ErrorCategory.EVIDENCE,
    ErrorCode.BLOCKED: ErrorCategory.EVIDENCE,
    ErrorCode.STALE_UPSTREAM: ErrorCategory.EVIDENCE,
    ErrorCode.STALE_SNAPSHOT: ErrorCategory.STATE,
    ErrorCode.RESERVED_SNAPSHOT: ErrorCategory.STATE,
    ErrorCode.UNAVAILABLE_POSITION: ErrorCategory.STATE,
    ErrorCode.CHECKS_FAILED: ErrorCategory.INPUT,
    ErrorCode.UNKNOWN_ASSESSMENT: ErrorCategory.REFERENCE,
    ErrorCode.NO_CONFLICT: ErrorCategory.STATE,
    ErrorCode.INVALID_CURSOR: ErrorCategory.INPUT,
    ErrorCode.STALE_CURSOR: ErrorCategory.STATE,
    ErrorCode.MISSING_INPUT: ErrorCategory.REFERENCE,
    ErrorCode.UNKNOWN_RUN: ErrorCategory.REFERENCE,
    ErrorCode.DERIVED_FACT: ErrorCategory.INPUT,
    ErrorCode.DERIVED_MISMATCH: ErrorCategory.STREAM,
    ErrorCode.NO_IMPACT_HOLD: ErrorCategory.REFERENCE,
    ErrorCode.INCOMPLETE_REVIEW: ErrorCategory.INPUT,
}


class Rejected(ValueError):
    def __init__(self, code: ErrorCode, event_id: str | None, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.event_id = event_id
        self.detail = detail

    @property
    def category(self) -> ErrorCategory:
        return CATEGORIES[self.code]
