"""Pages of gaps with signed cursors (GAP-04).

A cursor binds the query, the authorization view, the policy revision, the snapshot and the
position it was issued at. Using it after any of those change is refused as stale rather than
served from a list that has moved; a forged or edited cursor is refused as invalid.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import asdict, dataclass

from lacunary.domain import ErrorCode, Gap, GapQuery, Rejected
from lacunary.domain.codec import canonical
from lacunary.engine import Ranker, ReviewState, filter_gaps, rank

DEFAULT_PAGE = 20
MAX_PAGE = 100


@dataclass(frozen=True, slots=True)
class Page:
    gaps: tuple[Gap, ...]
    blocked: tuple[Gap, ...]
    total: int
    next_cursor: str | None
    snapshot: str | None
    seq: int


def page_gaps(
    state: ReviewState,
    query: GapQuery,
    *,
    view: str,
    policy: str,
    secret: bytes,
    cursor: str | None = None,
    limit: int = DEFAULT_PAGE,
    ranker: Ranker | None = None,
) -> Page:
    if not 1 <= limit <= MAX_PAGE:
        raise Rejected(ErrorCode.SCHEMA, None, f"limit must be between 1 and {MAX_PAGE}")
    binding: dict[str, object] = {
        "query": hashlib.sha256(canonical(asdict(query))).hexdigest(),
        "view": view,
        "policy": policy,
        "snapshot": state.snapshot,
        "seq": state.head,
        "ranker": ranker.version if ranker else None,
    }
    offset = 0 if cursor is None else _open(cursor, binding, secret)
    ranked = rank(state, ranker)
    actionable = filter_gaps(ranked.actionable, query, state)
    window = actionable[offset : offset + limit]
    end = offset + len(window)
    return Page(
        gaps=window,
        blocked=filter_gaps(ranked.blocked, query, state) if offset == 0 else (),
        total=len(actionable),
        next_cursor=_seal({**binding, "offset": end}, secret) if end < len(actionable) else None,
        snapshot=state.snapshot,
        seq=state.head,
    )


def _seal(payload: dict[str, object], secret: bytes) -> str:
    body = base64.urlsafe_b64encode(canonical(payload)).decode().rstrip("=")
    tag = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{tag}"


def _open(cursor: str, binding: dict[str, object], secret: bytes) -> int:
    try:
        body, tag = cursor.rsplit(".", 1)
        expected = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(tag, expected):
            raise ValueError("signature")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError as exc:
        raise Rejected(ErrorCode.INVALID_CURSOR, None, "the cursor is not valid") from exc
    offset = payload.pop("offset")
    if payload != binding:
        raise Rejected(
            ErrorCode.STALE_CURSOR,
            None,
            "the query, view, policy, snapshot or position changed; start a new page",
        )
    return int(offset)
