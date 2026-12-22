"""How a decorated call becomes facts (DEC-01, DEC-02, DEC-03, MOD-04, TXN-02, OBS-03).

Every instrumented call has a frame: its own call ID, the logical call and attempt it belongs to,
its parent and the root of the call tree. In controlled mode the intent is recorded before
dispatch and the observations commit with the end marker. In observe mode the intent, the
observations and the end marker commit together after the call, so failed and abandoned attempts
stay visible without slowing dispatch.

When the same operation is instrumented twice on one call path (a framework adapter and a manual
decorator), the innermost observation is kept: it is closest to the event. Outer frames of the
same operation record only their call markers.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterator
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

from lacunary.domain import (
    CallStarted,
    CallStatus,
    DeliveryRecorded,
    Fact,
    Rejected,
    RetrievalRecorded,
    SelectionRecorded,
)
from lacunary.domain.phases import phase
from lacunary.sdk.types import Call, CaptureError, Mode

if TYPE_CHECKING:
    from lacunary.sdk.session import Session

P = ParamSpec("P")
R = TypeVar("R")

Observer = Callable[["Session", Call], list[Fact]]
ITERABLE_OPERATIONS = ("retrieve", "select")


@dataclass(frozen=True, slots=True)
class Details:
    params: Callable[..., str] | None = None
    model: str | None = None


@dataclass(slots=True)
class Frame:
    session: Session
    call_id: str
    operation: str
    controlled: bool
    intent: CallStarted
    parent: Frame | None
    token: Token[Frame | None] | None = None
    inner_recorded: bool = False


class CaptureMixin:
    """The call-capture machinery behind `Review`'s decorators."""

    mode: Mode
    ids: Callable[[str], str]
    max_items: int
    _current: ContextVar[Session | None]
    _frame: ContextVar[Frame | None]
    _attempt: ContextVar[tuple[str, int] | None]
    _remote: ContextVar[tuple[str | None, str | None]]
    _operations: set[str]
    _latencies: deque[float]

    # Supplied by Review.
    def _count(self, **deltas: int) -> None:
        raise NotImplementedError

    def _signal(self, code: str, detail: str) -> None:
        raise NotImplementedError

    def _problem(self, exc: Exception) -> str:
        raise NotImplementedError

    def _host_marker(self, session: Session, call_id: str, reason: str) -> None:
        raise NotImplementedError

    def retrying(
        self,
        fn: Callable[P, R],
        *,
        attempts: int = 3,
        retry_on: tuple[type[BaseException], ...] = (Exception,),
        logical: str | None = None,
    ) -> Callable[P, R]:
        """Call `fn` up to `attempts` times. Every attempt of one logical call shares its
        logical ID and carries its attempt number, so retries never multiply credit (MOD-04)."""
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_retry(*args: P.args, **kwargs: P.kwargs) -> Any:
                name = logical or self.ids("logical")
                for attempt in range(1, attempts + 1):
                    token = self._attempt.set((name, attempt))
                    try:
                        return await fn(*args, **kwargs)
                    except retry_on:
                        if attempt == attempts:
                            raise
                        self._count(retried=1)
                    finally:
                        self._attempt.reset(token)
                raise AssertionError("unreachable")

            return async_retry  # type: ignore[return-value]

        @functools.wraps(fn)
        def retry(*args: P.args, **kwargs: P.kwargs) -> R:
            name = logical or self.ids("logical")
            for attempt in range(1, attempts + 1):
                token = self._attempt.set((name, attempt))
                try:
                    return fn(*args, **kwargs)
                except retry_on:
                    if attempt == attempts:
                        raise
                    self._count(retried=1)
                finally:
                    self._attempt.reset(token)
            raise AssertionError("unreachable")

        return retry

    def _decorator(
        self, operation: str, observe: Observer, details: Details
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        self._operations.add(operation)

        def decorate(fn: Callable[P, R]) -> Callable[P, R]:
            marks: frozenset[tuple[int, str]] = getattr(fn, "__lacunary__", frozenset())
            if (id(self), operation) in marks:
                self._count(duplicate_instrumentation=1)
                self._signal(
                    "DUPLICATE_INSTRUMENTATION",
                    f"{fn.__qualname__} already records {operation}; not wrapped again",
                )
                return fn
            wrapper: Any
            if inspect.isasyncgenfunction(fn) or inspect.isgeneratorfunction(fn):
                if operation not in ITERABLE_OPERATIONS:
                    raise TypeError(f"{operation} cannot wrap an iterator; record it directly")
                wrapper = self._iterating(fn, operation, observe, details)
            elif inspect.iscoroutinefunction(fn):
                wrapper = self._awaiting(fn, operation, observe, details)
            else:
                wrapper = self._calling(fn, operation, observe, details)
            wrapper.__lacunary__ = marks | {(id(self), operation)}
            return wrapper  # type: ignore[no-any-return]

        return decorate

    def _calling(self, fn: Any, operation: str, observe: Observer, details: Details) -> Any:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            frame = self._begin(operation, fn, details, args, kwargs)
            try:
                with phase("host"):
                    response = fn(*args, **kwargs)
            except BaseException as exc:
                self._fail(frame, exc)
                raise
            finally:
                self._release(frame)
            self._finish(frame, observe, args, kwargs, response)
            return response

        return wrapper

    def _awaiting(self, fn: Any, operation: str, observe: Observer, details: Details) -> Any:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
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

        return wrapper

    def _iterating(self, fn: Any, operation: str, observe: Observer, details: Details) -> Any:
        """Wrap a generator lazily: items pass through as the caller consumes them, with
        backpressure and close behavior intact. What was consumed is recorded when iteration
        ends; an early stop or cancellation records only the items actually received."""
        if inspect.isasyncgenfunction(fn):

            @functools.wraps(fn)
            async def agen(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
                frame = self._begin(operation, fn, details, args, kwargs, bind=False)
                inner = fn(*args, **kwargs)
                consumed: list[Any] = []
                status = CallStatus.OK
                try:
                    async for item in inner:
                        consumed.append(item)
                        yield item
                except GeneratorExit:
                    status = CallStatus.ABANDONED
                    await inner.aclose()
                    raise
                except asyncio.CancelledError:
                    status = CallStatus.CANCELLED
                    raise
                except BaseException as exc:
                    status = CallStatus.ERROR
                    self._fail(frame, exc)
                    raise
                finally:
                    if status is not CallStatus.ERROR:
                        self._finish(frame, observe, args, kwargs, consumed, status)

            return agen

        @functools.wraps(fn)
        def gen(*args: Any, **kwargs: Any) -> Iterator[Any]:
            frame = self._begin(operation, fn, details, args, kwargs, bind=False)
            inner = fn(*args, **kwargs)
            consumed: list[Any] = []
            status = CallStatus.OK
            try:
                for item in inner:
                    consumed.append(item)
                    yield item
            except GeneratorExit:
                status = CallStatus.ABANDONED
                inner.close()
                raise
            except BaseException as exc:
                status = CallStatus.ERROR
                self._fail(frame, exc)
                raise
            finally:
                if status is not CallStatus.ERROR:
                    self._finish(frame, observe, args, kwargs, consumed, status)

        return gen

    def _begin(
        self,
        operation: str,
        fn: Callable[..., Any],
        details: Details,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        bind: bool = True,
    ) -> Frame | None:
        """Before dispatch. Controlled mode needs a session and a durable intent, or the host
        function never runs."""
        session = self._current.get()
        if session is None:
            if self.mode is Mode.CONTROLLED:
                raise CaptureError("NO_SESSION", f"{fn.__qualname__} called outside a session")
            self._count(no_session=1)
            return None
        parent = self._frame.get()
        remote_parent, remote_root = self._remote.get()
        parent_id = parent.call_id if parent else remote_parent
        root = (parent.intent.root or parent.call_id) if parent else (remote_root or remote_parent)
        logical, attempt = self._attempt.get() or (None, 1)
        call_id = self.ids("call")
        controlled = self.mode is Mode.CONTROLLED
        try:
            parameters = details.params(*args, **kwargs) if details.params else None
        except Exception as exc:
            self._problem(exc)
            parameters = None
        intent = session.call_started(
            call_id,
            operation,
            fn.__qualname__,
            parent_id,
            logical=logical,
            root=root,
            attempt=attempt,
            parameters=parameters,
            model=details.model,
        )
        if controlled:
            try:
                session.record(intent)
            except Exception as exc:
                self._problem(exc)
                raise CaptureError("INTENT_NOT_RECORDED", str(exc)) from exc
            session._intents.add(call_id)
        frame = Frame(session, call_id, operation, controlled, intent, parent)
        if bind:
            frame.token = self._frame.set(frame)
        return frame

    def _release(self, frame: Frame | None) -> None:
        if frame is not None and frame.token is not None:
            self._frame.reset(frame.token)

    def _fail(self, frame: Frame | None, exc: BaseException) -> None:
        """The host raised. Record the attempt's end; never mask the host's error."""
        if frame is None:
            return
        status = CallStatus.CANCELLED if _is_cancellation(exc) else CallStatus.ERROR
        end = frame.session.call_ended(frame.call_id, status, type(exc).__name__)
        try:
            frame.session.record(*([end] if frame.controlled else [frame.intent, end]))
            frame.session._intents.discard(frame.call_id)
        except Exception as recording:
            self._problem(recording)

    def _finish(
        self,
        frame: Frame | None,
        observe: Observer,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        response: Any,
        status: CallStatus = CallStatus.OK,
    ) -> None:
        if frame is None:
            return
        session = frame.session
        call = Call(call_id=frame.call_id, args=args, kwargs=kwargs, response=response)
        started = time.perf_counter()
        try:
            if frame.inner_recorded:
                self._count(nested_deduplicated=1)
                facts: list[Fact] = []
            else:
                with phase("extraction"):
                    observed = observe(session, call)
                facts = self._bounded(session, frame.call_id, observed)
            if any(not isinstance(f, CallStarted) for f in facts):
                ancestor = frame.parent
                while ancestor is not None:
                    if ancestor.operation == frame.operation:
                        ancestor.inner_recorded = True
                    ancestor = ancestor.parent
            returned, truncated = _outcome(facts)
            end = session.call_ended(frame.call_id, status, returned=returned, truncated=truncated)
            session.record(*([*facts, end] if frame.controlled else [frame.intent, *facts, end]))
            session._intents.discard(frame.call_id)
        except Exception as exc:
            code = self._problem(exc)
            self._unrecorded(frame, code, exc)
            if frame.controlled:
                raise CaptureError(code, str(exc)) from exc
        finally:
            self._latencies.append((time.perf_counter() - started) * 1000)

    def _bounded(self, session: Session, call_id: str, facts: list[Fact]) -> list[Fact]:
        """Keep each observation within the configured size; say what was cut (DEC-03)."""
        out: list[Fact] = []
        for fact in facts:
            if isinstance(fact, RetrievalRecorded | SelectionRecorded):
                total = len(fact.refs) + len(fact.spans)
                if total > self.max_items:
                    keep = self.max_items
                    refs = fact.refs[:keep]
                    fact = replace(fact, refs=refs, spans=fact.spans[: keep - len(refs)])
                    out.append(
                        session.capture_degraded(
                            f"capture bounded: kept {self.max_items} of {total} references",
                            (f"call {call_id}",),
                        )
                    )
                    self._count(truncated_captures=1)
            out.append(fact)
        return out

    def _unrecorded(self, frame: Frame, code: str, exc: Exception) -> None:
        """The call ran but its evidence could not be recorded. Close the attempt as unknown, so
        it earns nothing, and leave a durable marker for reconciliation. If even that fails, fall
        back to a host marker outside the ledger (TXN-03)."""
        session = frame.session
        detail = exc.detail if isinstance(exc, Rejected) else type(exc).__name__
        end = session.call_ended(frame.call_id, CallStatus.UNKNOWN, type(exc).__name__)
        marker = session.capture_degraded(f"{code}: {detail}", (f"call {frame.call_id}",))
        try:
            session.record(*([end, marker] if frame.controlled else [frame.intent, end, marker]))
            session._intents.discard(frame.call_id)
        except Exception as recording:
            self._problem(recording)
            self._host_marker(session, frame.call_id, f"{code}: {detail}")


def _outcome(facts: list[Fact]) -> tuple[int | None, bool]:
    """How many references a call returned or delivered, and whether any were truncated."""
    kinds = RetrievalRecorded | SelectionRecorded | DeliveryRecorded
    observed = [f for f in facts if isinstance(f, kinds)]
    if not observed:
        return None, False
    returned, truncated = 0, False
    for fact in observed:
        if isinstance(fact, DeliveryRecorded):
            returned += len(fact.full) + len(fact.partial) + len(fact.spans)
            truncated = truncated or bool(fact.partial)
        else:
            returned += len(fact.refs) + len(fact.spans)
    return returned, truncated


def _is_cancellation(exc: BaseException) -> bool:
    return isinstance(exc, asyncio.CancelledError | KeyboardInterrupt | GeneratorExit)
