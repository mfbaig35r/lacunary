"""`configure` and the review handle: decorators that record what a host pipeline already does.

Decorated functions keep their signature, return value identity, exceptions and cancellation.

In observe mode a recording problem is counted and signaled, and the host carries on.

In controlled mode every call records a durable intent before it dispatches, then commits its
observations together with an end marker. A call with no session, or whose intent cannot be
recorded, never runs. A crash between dispatch and the end marker leaves an unresolved intent for
`Session.reconcile`; nothing is redispatched automatically (DEC-02, TXN-02).
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import uuid
from collections.abc import Callable, Sequence
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, ParamSpec, TypeVar

from lacunary.application import (
    AssessmentValidator,
    Authorizer,
    Executor,
    Ledger,
    OwnerAuthorizer,
)
from lacunary.application.ledger import utc_now
from lacunary.domain import (
    CallStatus,
    Completeness,
    DeliveryRecorded,
    Fact,
    Rejected,
    RetrievalRecorded,
    Scope,
    SelectionRecorded,
    Span,
)
from lacunary.sdk.session import Session, SessionContext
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


def configure(
    store: str = "sqlite:///review.db",
    *,
    mode: Mode | str = Mode.OBSERVE,
    on_health: Callable[[str, str], None] | None = None,
    ids: Callable[[str], str] | None = None,
    clock: Callable[[], datetime] = utc_now,
    authorizer: Authorizer | None = None,
    executor: Executor | None = None,
    validators: Sequence[AssessmentValidator] = (),
) -> Review:
    """Open an independent review handle. Nothing is patched globally. Without an authorizer,
    only the store's owner may act (deny by default)."""
    if not store.startswith(SQLITE):
        raise ValueError(
            f"unsupported store {store!r}. The local profile supports sqlite:///<path> "
            "(sqlite:///:memory: for tests); shared stores arrive with the service profile."
        )
    path = store[len(SQLITE) :] or ":memory:"
    ledger = Ledger(SqliteStore(path), clock)
    return Review(
        ledger,
        Mode(mode),
        on_health,
        ids or _random_id,
        authorizer or OwnerAuthorizer(ledger.owner),
        executor,
        validators,
    )


class Review:
    def __init__(
        self,
        ledger: Ledger,
        mode: Mode,
        on_health: Callable[[str, str], None] | None,
        ids: Callable[[str], str],
        authorizer: Authorizer | None = None,
        executor: Executor | None = None,
        validators: Sequence[AssessmentValidator] = (),
    ) -> None:
        self.ledger = ledger
        self.authorizer = authorizer or OwnerAuthorizer(ledger.owner)
        self.executor = executor
        self.validators = tuple(validators)
        self._operations: set[str] = set()
        self.mode = mode
        self.ids = ids
        self._on_health = on_health
        self._health = Health()
        self._current: ContextVar[Session | None] = ContextVar(
            f"lacunary.session.{id(self)}", default=None
        )
        self._call: ContextVar[str | None] = ContextVar(f"lacunary.call.{id(self)}", default=None)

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
        `refs`, verbatim `spans`, or host `chunks` resolved through `chunk_map`. `params`, if
        given, receives the call's arguments and returns a sanitized reference to them. `cache`
        returns the cache version when the result came from a cache."""
        select = self._selector("retrieve", refs, spans, chunks, chunk_map)

        def observe(session: Session, call: Call) -> list[Fact]:
            hit = cache(call.response) if cache else None
            if hit:
                self._count(cache_hits=1)
            return [session.retrieval(*select(call.response), cache=hit)]

        return self._decorator("retrieve", observe, _Details(params))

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

        return self._decorator("select", observe, _Details(params))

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

        return self._decorator("submit", observe, _Details(params, model))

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

        return self._decorator("analyze", observe, _Details(params, model))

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

    def _decorator(
        self, operation: str, observe: Observer, details: _Details
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        self._operations.add(operation)

        def decorate(fn: Callable[P, R]) -> Callable[P, R]:
            if inspect.iscoroutinefunction(fn):

                @functools.wraps(fn)
                async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                    frame = self._begin(operation, fn, details, args, kwargs)
                    try:
                        response = await fn(*args, **kwargs)
                    except BaseException as exc:
                        self._fail(frame, exc)
                        raise
                    finally:
                        self._release(frame)
                    self._finish(frame, observe, args, kwargs, response)
                    return response

                return async_wrapper  # type: ignore[return-value]

            @functools.wraps(fn)
            def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                frame = self._begin(operation, fn, details, args, kwargs)
                try:
                    response = fn(*args, **kwargs)
                except BaseException as exc:
                    self._fail(frame, exc)
                    raise
                finally:
                    self._release(frame)
                self._finish(frame, observe, args, kwargs, response)
                return response

            return wrapper

        return decorate

    def _begin(
        self,
        operation: str,
        fn: Callable[..., Any],
        details: _Details,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> _Frame | None:
        """Before dispatch. Controlled mode needs a session and a durable intent, or the host
        function never runs."""
        session = self._current.get()
        if session is None:
            if self.mode is Mode.CONTROLLED:
                raise CaptureError("NO_SESSION", f"{fn.__qualname__} called outside a session")
            self._count(no_session=1)
            log.debug("lacunary: %s called outside a session; not recorded", fn.__qualname__)
            return None
        call_id = self.ids("call")
        controlled = self.mode is Mode.CONTROLLED
        if controlled:
            try:
                parameters = details.params(*args, **kwargs) if details.params else None
                intent = session.call_started(
                    call_id,
                    operation,
                    fn.__qualname__,
                    self._call.get(),
                    parameters=parameters,
                    model=details.model,
                )
                session.record(intent)
            except Exception as exc:
                self._problem(exc)
                raise CaptureError("INTENT_NOT_RECORDED", str(exc)) from exc
        return _Frame(session, call_id, controlled, self._call.set(call_id))

    def _release(self, frame: _Frame | None) -> None:
        if frame is not None:
            self._call.reset(frame.token)

    def _fail(self, frame: _Frame | None, exc: BaseException) -> None:
        """The host raised. Record the end of a controlled call; never mask the host's error."""
        if frame is None or not frame.controlled:
            return
        status = CallStatus.CANCELLED if _is_cancellation(exc) else CallStatus.ERROR
        try:
            frame.session.record(
                frame.session.call_ended(frame.call_id, status, type(exc).__name__)
            )
        except Exception as recording:
            self._problem(recording)

    def _finish(
        self,
        frame: _Frame | None,
        observe: Observer,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        response: Any,
    ) -> None:
        """After a successful dispatch: commit the observations, and in controlled mode the end
        marker with them, as one atomic command."""
        if frame is None:
            return
        session = frame.session
        call = Call(call_id=frame.call_id, args=args, kwargs=kwargs, response=response)
        try:
            facts = observe(session, call)
            if frame.controlled:
                returned, truncated = _outcome(facts)
                facts.append(
                    session.call_ended(
                        frame.call_id, CallStatus.OK, returned=returned, truncated=truncated
                    )
                )
            if facts:
                session.record(*facts)
        except Exception as exc:
            code = self._problem(exc)
            if frame.controlled:
                self._close_unknown(frame, exc)
                raise CaptureError(code, str(exc)) from exc
            self._mark_degraded(session, frame.call_id, code, exc)

    def _mark_degraded(self, session: Session, call_id: str, code: str, exc: Exception) -> None:
        """Observe mode carried on without a record. Leave a durable marker saying so, for
        reconciliation; if the ledger cannot take even that, the health signal is all there is."""
        detail = exc.detail if isinstance(exc, Rejected) else type(exc).__name__
        try:
            session.record(session.capture_degraded(f"{code}: {detail}", (f"call {call_id}",)))
        except Exception as recording:
            self._problem(recording)

    def _close_unknown(self, frame: _Frame, exc: Exception) -> None:
        """The call ran but its evidence could not be recorded: close the intent as unknown so
        it earns nothing. If even that fails, the intent stays visibly unresolved."""
        try:
            frame.session.record(
                frame.session.call_ended(frame.call_id, CallStatus.UNKNOWN, type(exc).__name__)
            )
        except Exception as recording:
            self._problem(recording)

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

    def _signal(self, code: str, detail: str) -> None:
        h = self._health
        problem = f"{code}: {detail}"
        self._health = replace(h, last_problem=problem, problems=(*h.problems[-99:], problem))
        log.warning("lacunary capture problem: %s", problem)
        if self._on_health is not None:
            self._on_health(code, detail)


Observer = Callable[[Session, Call], list[Fact]]


@dataclass(frozen=True, slots=True)
class _Details:
    params: Callable[..., str] | None = None
    model: str | None = None


def _outcome(facts: list[Fact]) -> tuple[int | None, bool]:
    """How many references a call returned or delivered, and whether any were truncated."""
    if not facts:
        return None, False
    returned, truncated = 0, False
    for fact in facts:
        if isinstance(fact, RetrievalRecorded | SelectionRecorded):
            returned += len(fact.refs) + len(fact.spans)
        elif isinstance(fact, DeliveryRecorded):
            returned += len(fact.full) + len(fact.partial) + len(fact.spans)
            truncated = truncated or bool(fact.partial)
        else:
            return None, False
    return returned, truncated


@dataclass(frozen=True, slots=True)
class _Frame:
    session: Session
    call_id: str
    controlled: bool
    token: Token[str | None]


def _is_cancellation(exc: BaseException) -> bool:
    return isinstance(exc, asyncio.CancelledError | KeyboardInterrupt | GeneratorExit)


def _random_id(kind: str) -> str:
    return uuid.uuid4().hex
