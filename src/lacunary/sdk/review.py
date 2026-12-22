"""`configure` and the review handle: decorators that record what a host pipeline already does.

Decorated functions keep their signature, return value identity, exceptions and cancellation.

In observe mode a recording problem is counted and signaled, and the host carries on.

In controlled mode every call records a durable intent before it dispatches, then commits its
observations together with an end marker. A call with no session, or whose intent cannot be
recorded, never runs. A crash between dispatch and the end marker leaves an unresolved intent for
`Session.reconcile`; nothing is redispatched automatically (DEC-02, TXN-02).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import statistics
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from lacunary.application import (
    AssessmentValidator,
    Authorizer,
    Executor,
    Ledger,
    OwnerAuthorizer,
    Plugins,
    TelemetrySink,
)
from lacunary.application.ledger import utc_now
from lacunary.domain import (
    CaptureDegraded,
    Completeness,
    Fact,
    Provenance,
    Rejected,
    Scope,
    Span,
)
from lacunary.domain.codec import canonical, encode_scope
from lacunary.sdk.capture import CaptureMixin, Details, Frame
from lacunary.sdk.config import Config, load_config
from lacunary.sdk.session import PRODUCER, Session, SessionContext
from lacunary.sdk.types import (
    Assessment,
    Call,
    Capabilities,
    CaptureError,
    ChunkMap,
    Handoff,
    Health,
    Mode,
)
from lacunary.stores import SqliteStore

P = ParamSpec("P")
R = TypeVar("R")

log = logging.getLogger("lacunary")
log.addHandler(logging.NullHandler())  # the host decides where capture warnings go

SQLITE = "sqlite:///"
DEFAULT_MAX_ITEMS = 256


class ContextError(PermissionError):
    """A context token was forged, expired or presented in the wrong scope (DEC-01)."""


def configure(
    store: str | None = None,
    *,
    mode: Mode | str | None = None,
    on_health: Callable[[str, str], None] | None = None,
    ids: Callable[[str], str] | None = None,
    clock: Callable[[], datetime] = utc_now,
    authorizer: Authorizer | None = None,
    executor: Executor | None = None,
    validators: Sequence[AssessmentValidator] = (),
    telemetry: TelemetrySink | None = None,
    max_items: int | None = None,
    host_markers: str | Path | None = None,
    config: str | Path | None = None,
    host: Mapping[str, int] | None = None,
    secrets: Callable[[str], bytes] | None = None,
) -> Review:
    """Open an independent review handle. Nothing is patched globally. Without an authorizer,
    only the store's owner may act (deny by default). For a file store, capture problems the
    ledger cannot take are written beside it in `<path>.capture-markers.jsonl`.

    `store`, `mode` and `max_items` override the config file and `LACUNARY_` environment
    settings (see `lacunary.load_config`); `host` sets limits none of them may exceed. `secrets`
    returns the signing key for a name ("cursor", "context"); without it, keys live in the
    store, which suits a single-user local file only."""
    if store is not None and not store.startswith(SQLITE):
        raise ValueError(
            f"unsupported store {store!r}. The local profile supports sqlite:///<path> "
            "(sqlite:///:memory: for tests); shared stores arrive with the service profile."
        )
    explicit = {
        "storage_url": store,
        "capture_mode": str(Mode(mode)) if mode is not None else None,
        "max_batch_items": max_items,
    }
    settings = load_config(
        config, arguments={k: v for k, v in explicit.items() if v is not None}, host=host
    )
    store, max_items = settings.storage_url, settings.max_batch_items
    path = store[len(SQLITE) :] or ":memory:"
    ledger = Ledger(SqliteStore(path), clock, secrets=secrets)
    markers = host_markers or (None if path == ":memory:" else f"{path}.capture-markers.jsonl")
    review = Review(
        ledger,
        Mode(settings.capture_mode),
        on_health,
        ids or _random_id,
        authorizer or OwnerAuthorizer(ledger.owner),
        executor,
        validators,
        telemetry=telemetry,
        max_items=max_items,
        host_markers=Path(markers) if markers else None,
    )
    review.settings = settings
    review.config_digest = _digest(
        {
            **settings.redacted(),
            "policy": ledger.policy.revision,
            "authorizer": type(review.authorizer).__name__,
            "executor": type(executor).__name__ if executor else None,
            "validators": [type(v).__name__ for v in validators],
            "telemetry": type(telemetry).__name__ if telemetry else None,
        }
    )
    return review


class Review(CaptureMixin):
    def __init__(
        self,
        ledger: Ledger,
        mode: Mode,
        on_health: Callable[[str, str], None] | None,
        ids: Callable[[str], str],
        authorizer: Authorizer | None = None,
        executor: Executor | None = None,
        validators: Sequence[AssessmentValidator] = (),
        *,
        telemetry: TelemetrySink | None = None,
        max_items: int = DEFAULT_MAX_ITEMS,
        host_markers: Path | None = None,
    ) -> None:
        self.ledger = ledger
        self.mode = mode
        self.ids = ids
        self.authorizer = authorizer or OwnerAuthorizer(ledger.owner)
        self.executor = executor
        self.validators = tuple(validators)
        self.telemetry = telemetry
        self.max_items = max_items
        self.host_markers = host_markers
        self.settings = Config(capture_mode=str(mode), max_batch_items=max_items)
        self.config_digest = _digest(self.settings.redacted())
        self._on_health = on_health
        self._health = Health()
        self._operations: set[str] = set()
        self._latencies: deque[float] = deque(maxlen=1000)
        self._current: ContextVar[Session | None] = ContextVar(
            f"lacunary.session.{id(self)}", default=None
        )
        self._frame: ContextVar[Frame | None] = ContextVar(
            f"lacunary.frame.{id(self)}", default=None
        )
        self._attempt: ContextVar[tuple[str, int] | None] = ContextVar(
            f"lacunary.attempt.{id(self)}", default=None
        )
        self._remote: ContextVar[tuple[str | None, str | None]] = ContextVar(
            f"lacunary.remote.{id(self)}", default=(None, None)
        )
        if self.pending_host_markers():
            self._health = replace(self._health, capture_unknown=True)

    @property
    def health(self) -> Health:
        return self._health

    def session(
        self,
        scope: Scope,
        actor: str,
        run_id: str | None = None,
        role: str = "agent",
        principal: str | None = None,
    ) -> SessionContext:
        """A session pins the trusted actor, role and principal; extracted model output never
        sets them. The principal is who the authorizer checks, by default the store's owner."""
        return SessionContext(
            self,
            lambda: Session(
                self,
                scope,
                actor,
                run_id or self.ids("run"),
                role,
                principal or self.ledger.owner,
            ),
        )

    def attach(self, token: str, scope: Scope | None = None) -> SessionContext:
        """Continue a session in another task, thread or process from `Session.token()`. The
        token must be genuine, unexpired and, if `scope` is given, for that scope. Calls made
        here keep their parent and root links to the issuing call."""
        payload = self._open_token(token)
        issued_scope = Scope(**payload["scope"])
        if scope is not None and scope != issued_scope:
            raise ContextError("the context token was issued for another scope")
        remote = (payload.get("parent"), payload.get("root"))

        def factory() -> Session:
            session = Session(
                self,
                issued_scope,
                payload["actor"],
                payload["run_id"],
                payload["role"],
                payload["principal"],
                owns_run=False,
            )
            session._remote = remote
            return session

        return SessionContext(self, factory)

    def current(self) -> Session | None:
        return self._current.get()

    def capabilities(self, scope: Scope) -> Capabilities:
        """What this wiring can establish, negotiated from what the host actually provided."""
        manifest = self.ledger.state(scope).manifest
        complete = manifest is not None and manifest.completeness is Completeness.COMPLETE
        caps = Capabilities(
            activity=bool(self._operations & {"retrieve", "select", "submit", "analyze"}),
            percentages=complete,
            delivery="submit" in self._operations,
            objective_coverage="analyze" in self._operations,
            execution=self.executor is not None,
        )
        notes = []
        if not caps.percentages:
            notes.append("no complete inventory: counts only, no percentages")
        if not caps.delivery:
            notes.append("no receipt extractor: model delivery cannot be established")
        if not caps.execution:
            notes.append("no executor: next actions are recommendations only")
        return replace(caps, notes=tuple(notes))

    def health_report(self, scope: Scope, plugins: Plugins | None = None) -> dict[str, Any]:
        """Recorder health (OPS-01). The capture counters live in this process, so they are
        reported even when the event store cannot be read. Pass the host's `Plugins` to include
        plugin timeouts and failures."""
        h = self._health
        latencies = sorted(self._latencies)
        report: dict[str, Any] = {
            "capture": {
                "accepted": h.accepted,
                "retried": h.retried,
                "deduplicated": h.deduplicated,
                "rejected": h.rejected,
                "dropped": h.failed,
                "no_session": h.no_session,
                "unknown_receipts": h.unknown_receipts,
                "unresolved_chunks": h.unresolved_chunks,
                "cache_hits": h.cache_hits,
                "nested_deduplicated": h.nested_deduplicated,
                "truncated_captures": h.truncated_captures,
                "duplicate_instrumentation": h.duplicate_instrumentation,
                "pending_at_exit": h.pending_at_exit,
                "host_markers": len(self.pending_host_markers()),
                "latency_ms": {
                    "p50": round(statistics.median(latencies), 3) if latencies else None,
                    "max": round(latencies[-1], 3) if latencies else None,
                    "samples": len(latencies),
                },
            },
            "capture_health": "unknown" if h.capture_unknown else "ok",
        }
        if plugins is not None:
            report["plugins"] = {
                "loaded": {name: info.version for name, info in plugins.loaded.items()},
                "timeouts": plugins.timeouts,
                "failures": plugins.failures,
            }
        try:
            state = self.ledger.state(scope)
            stored = self.ledger.store.head(scope).projection
            verification = self.ledger.verify(scope)
            rejections = self.ledger.store.rejections(scope)
        except Exception as exc:
            report["ledger"] = f"unavailable: {type(exc).__name__}"
            report["capture_health"] = "unknown"
            return report
        report["ledger"] = {
            "unconfirmed_deliveries": len(state.claimed),
            "unknown_mappings": state.unmapped_spans,
            "stale_snapshot_rejections": sum(
                1 for r in rejections if r["code"] == "STALE_SNAPSHOT"
            ),
            "unresolved_intents": len(state.open_calls),
            "open_degradations": len(state.degraded),
            "incomplete_runs": len(state.open_runs),
            "projection_lag": state.head - (stored["seq"] if stored else 0),
            "replay_errors": list(verification.problems),
            "backlog_age_ms": 0,  # local commits are synchronous: nothing waits in a queue
        }
        if state.degraded and report["capture_health"] == "ok":
            report["capture_health"] = "degraded"
        return report

    def pending_host_markers(self) -> list[dict[str, Any]]:
        if self.host_markers is None or not self.host_markers.exists():
            return []
        lines = self.host_markers.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def reconcile_host_markers(self) -> int:
        """Move capture problems recorded outside the ledger into it as degradation markers, then
        clear the file. Returns how many were moved."""
        markers = self.pending_host_markers()
        for marker in markers:
            scope = Scope(**marker["scope"])
            snapshot = self.ledger.state(scope).snapshot or ":unbound"
            fact = CaptureDegraded(
                event_id=self.ids("event"),
                scope=scope,
                snapshot=snapshot,
                reason=f"recovered host marker: {marker['reason']}"[:2000],
                missing=(f"call {marker['call']}",),
            )
            self.ledger.submit(
                scope, self.ids("command"), [fact], Provenance(producer=f"{PRODUCER}.host-markers")
            )
        if self.host_markers is not None and self.host_markers.exists():
            self.host_markers.write_text("", encoding="utf-8")
        self._health = replace(self._health, capture_unknown=False)
        return len(markers)

    def retrieve(
        self,
        *,
        refs: Callable[[Any], Sequence[str]] | None = None,
        spans: Callable[[Any], Sequence[Span]] | None = None,
        chunks: Callable[[Any], Sequence[str]] | None = None,
        chunk_map: ChunkMap | None = None,
        params: Callable[..., str] | None = None,
        cache: Callable[[Any], str | None] | None = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record what a retrieval returned to its caller. Give exactly one selector: unit
        `refs`, verbatim `spans`, or host `chunks` resolved through `chunk_map` (see
        `lacunary.attr` and `lacunary.key` for selecting by attribute or key). `params`, if given,
        receives the call's arguments and returns a sanitized reference to them. `cache` returns
        the cache version when the result came from a cache. Generator functions are recorded
        lazily as the caller consumes them."""
        select = self._selector("retrieve", refs, spans, chunks, chunk_map)

        def observe(session: Session, call: Call) -> list[Fact]:
            hit = cache(call.response) if cache else None
            if hit:
                self._count(cache_hits=1)
            return [session.retrieval(*select(call.response), cache=hit)]

        return self._decorator("retrieve", observe, Details(params))

    def select(
        self,
        *,
        refs: Callable[[Any], Sequence[str]] | None = None,
        spans: Callable[[Any], Sequence[Span]] | None = None,
        chunks: Callable[[Any], Sequence[str]] | None = None,
        chunk_map: ChunkMap | None = None,
        stage: str = "selection",
        params: Callable[..., str] | None = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record what a reranker or prompt builder kept. Selection is not delivery."""
        choose = self._selector("select", refs, spans, chunks, chunk_map)

        def observe(session: Session, call: Call) -> list[Fact]:
            return [session.selection(*choose(call.response), stage=stage)]

        return self._decorator("select", observe, Details(params))

    def submit(
        self,
        *,
        receipt: Callable[[Call], Handoff | None],
        boundary: str = "model",
        chunk_map: ChunkMap | None = None,
        model: str | None = None,
        params: Callable[..., str] | None = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record what an acknowledged request delivered. The receipt extractor sees the final
        request and response and returns what was confirmed sent, or None when it cannot tell."""

        def observe(session: Session, call: Call) -> list[Fact]:
            handoff = receipt(call)
            if handoff is None:
                self._count(unknown_receipts=1)
                self._signal("unknown_receipt", f"no confirmed spans for call {call.call_id}")
                return []
            if handoff.cache is not None:  # an answer cache hit delivers nothing new (OBS-04)
                self._count(cache_hits=1)
                return []
            located = list(handoff.spans)
            if handoff.chunks:
                if chunk_map is None:
                    raise ValueError("a Handoff with chunks needs submit(chunk_map=...)")
                located += self._resolve(chunk_map, handoff.chunks)
            return [
                session.delivery(
                    handoff.full, handoff.partial, boundary, located, verified=not handoff.claimed
                )
            ]

        return self._decorator("submit", observe, Details(params, model))

    def analyze(
        self,
        *,
        result: Callable[[Any], Assessment | None],
        model: str | None = None,
        prompt: str | None = None,
        params: Callable[..., str] | None = None,
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record the structured answer a function produced. None means it produced no answer.
        `model` and `prompt` name the revisions that produced it."""

        def observe(session: Session, call: Call) -> list[Fact]:
            answer = result(call.response)
            if answer is None:
                return []
            return [
                session.answer(answer, model=answer.model or model, prompt=answer.prompt or prompt)
            ]

        return self._decorator("analyze", observe, Details(params, model))

    def close(self) -> None:
        self.ledger.close()

    def _selector(
        self,
        name: str,
        refs: Callable[[Any], Sequence[str]] | None,
        spans: Callable[[Any], Sequence[Span]] | None,
        chunks: Callable[[Any], Sequence[str]] | None,
        chunk_map: ChunkMap | None,
    ) -> Callable[[Any], tuple[list[str], list[Span]]]:
        if sum(s is not None for s in (refs, spans, chunks)) != 1:
            raise ValueError(f"{name} needs exactly one of refs, spans or chunks")
        if chunks is not None and chunk_map is None:
            raise ValueError(f"{name}(chunks=...) needs a chunk_map to resolve them")

        def pick(response: Any) -> tuple[list[str], list[Span]]:
            found = list(refs(response)) if refs else []
            located = list(spans(response)) if spans else []
            if chunks is not None:
                located += self._resolve(chunk_map, chunks(response))
            return found, located

        return pick

    def _resolve(self, chunk_map: ChunkMap | None, chunk_ids: Sequence[str]) -> list[Span]:
        """Resolve chunks to spans. Unresolved chunks are signaled, never guessed."""
        assert chunk_map is not None
        mapping = chunk_map.map_chunks(list(chunk_ids))
        for chunk_id, reason in mapping.problems:
            self._count(unresolved_chunks=1)
            self._signal("UNRESOLVED_CHUNK", f"{chunk_id}: {reason}")
        return list(mapping.spans)

    def _token(self, payload: dict[str, Any]) -> str:
        body = base64.urlsafe_b64encode(canonical(payload)).decode().rstrip("=")
        tag = hmac.new(self.ledger.secret("context"), body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{tag}"

    def _open_token(self, token: str) -> dict[str, Any]:
        try:
            body, tag = token.rsplit(".", 1)
            expected = hmac.new(
                self.ledger.secret("context"), body.encode(), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(tag, expected):
                raise ValueError("signature")
            payload: dict[str, Any] = json.loads(
                base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
            )
        except ValueError as exc:
            raise ContextError("the context token is not genuine") from exc
        if datetime.fromisoformat(payload["expires"]) <= datetime.fromisoformat(self.ledger.now()):
            raise ContextError("the context token has expired")
        return payload

    def _issue(self, session: Session, ttl: timedelta) -> str:
        frame = self._frame.get()
        remote_parent, remote_root = session._remote
        parent = frame.call_id if frame else remote_parent
        root = (frame.intent.root or frame.call_id) if frame else (remote_root or remote_parent)
        expires = datetime.fromisoformat(self.ledger.now()) + ttl
        return self._token(
            {
                "scope": encode_scope(session.scope),
                "actor": session.actor,
                "role": session.role,
                "principal": session.principal,
                "run_id": session.run_id,
                "parent": parent,
                "root": root,
                "expires": expires.isoformat(),
            }
        )

    def _host_marker(self, session: Session, call_id: str, reason: str) -> None:
        """The ledger could not take even a degradation marker: leave a durable marker on the
        host, and report capture health as unknown until it is reconciled (TXN-03)."""
        self._health = replace(self._health, capture_unknown=True)
        if self.host_markers is None:
            return
        line = json.dumps(
            {
                "scope": encode_scope(session.scope),
                "call": call_id,
                "reason": reason,
                "at": self.ledger.now(),
            }
        )
        fd = os.open(self.host_markers, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def _problem(self, exc: Exception) -> str:
        if isinstance(exc, Rejected):
            code, detail = str(exc.code), exc.detail
            self._count(rejected=1)
        else:
            code, detail = type(exc).__name__, str(exc)
            self._count(failed=1)
        self._signal(code, detail)
        return code

    def _count(self, **deltas: int) -> None:
        h = self._health
        self._health = replace(h, **{k: getattr(h, k) + v for k, v in deltas.items()})
        if self.telemetry is not None:
            for name, value in deltas.items():
                try:
                    self.telemetry.metric(
                        f"lacunary.capture.{name}", value, {"mode": str(self.mode)}
                    )
                except Exception:  # telemetry must never break capture
                    log.debug("telemetry metric failed", exc_info=True)

    def _signal(self, code: str, detail: str) -> None:
        h = self._health
        problem = f"{code}: {detail}"
        self._health = replace(h, last_problem=problem, problems=(*h.problems[-99:], problem))
        log.warning("lacunary capture problem: %s", problem)
        if self.telemetry is not None:
            try:
                self.telemetry.diagnostic("capture.problem", {"code": code, "detail": detail})
            except Exception:
                log.debug("telemetry diagnostic failed", exc_info=True)
        if self._on_health is not None:
            self._on_health(code, detail)


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _random_id(kind: str) -> str:
    return uuid.uuid4().hex


__all__ = ["CaptureError", "ContextError", "Review", "configure"]
